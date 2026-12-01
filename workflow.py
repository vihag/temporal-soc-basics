"""The workflow DECIDES: what happens next, in what order, and who must approve.

It does no I/O itself. It only calls activities, waits, and keeps state.
Temporal records every step in the event history, so if the worker dies the
workflow is replayed from that history and carries on where it left off.
The review loop mirrors GenerateReportWorkflow in Temporal's durable-AI tutorial.
"""

import dataclasses
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy, SearchAttributeKey
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from activities import (
        ai_investigate,
        ai_triage,
        contain,
        create_pdf,
        fetch_alert,
        llm_call,
        run_tool,
        save_case,
        submit_to_soar,
        undo_containment,
    )
    from models import (
        MAX_DRAFTS,
        CaseInput,
        CaseStatus,
        Containment,
        LLMCallInput,
        PDFGenerationInput,
        ToolCall,
        UserDecision,
        UserDecisionSignal,
    )

# Retries are configuration, not code: wait 2s, 4s, 8s, 16s, then every 30s until the service
# is back (no attempt limit). Errors raised as non-retryable (bad input) fail at once instead.
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
)
QUICK = {"start_to_close_timeout": timedelta(seconds=15), "retry_policy": RETRY}

# Search attributes: indexed fields you can filter on in the Temporal UI, e.g. CaseStatus="FILED".
# Registered on the dev server in docker-compose.yml (--search-attribute CaseStatus=Keyword).
CASE_STATUS = SearchAttributeKey.for_keyword("CaseStatus")
SEVERITY = SearchAttributeKey.for_keyword("Severity")
# Final stage -> the stage shown while that outcome is being saved. The case only shows the
# final stage once save_case has succeeded (e.g. CLOSING while Postgres is down, then CLOSED).
FINISHING = {
    "CLOSED": "CLOSING",
    "FILED": "FILING",
    "REJECTED": "REJECTING",
    "ESCALATED": "ESCALATING",
    "ROLLED_BACK": "ROLLING_BACK",
    "INVALID": "INVALIDATING",
}
TRY_AGAIN = (UserDecision.REWRITE, UserDecision.WIDEN, UserDecision.LENS)


@workflow.defn
class CaseWorkflow:
    def __init__(self) -> None:
        self.case = CaseStatus(alert_id="", status="NEW")
        # Signal data lands here. WAIT means "no decision yet" (same as the tutorial).
        self._user_decision = UserDecisionSignal(decision=UserDecision.WAIT)

    # Signal = a fire-and-forget message from the analyst, saved in the event history.
    @workflow.signal
    async def user_decision_signal(self, decision_data: UserDecisionSignal) -> None:
        self._user_decision = decision_data  # just store it; the run loop below acts on it

    # Update = like a Signal, but the sender waits for an answer, and a validator can refuse it
    # before it is accepted (a refused Update leaves no trace in the event history).
    @workflow.update
    async def decide(self, decision_data: UserDecisionSignal) -> str:
        self._user_decision = decision_data
        draft = self.case.drafts
        await workflow.wait_condition(lambda: self.case.status != "PENDING_REVIEW")
        return (
            f"{decision_data.decision} accepted on draft {draft}. Case is now {self.case.status}."
        )

    @decide.validator
    def validate_decide(self, decision_data: UserDecisionSignal) -> None:
        if (
            self.case.status != "PENDING_REVIEW"
            or self._user_decision.decision != UserDecision.WAIT
        ):
            raise ValueError(f"Case is {self.case.status}: there is no draft waiting for review")
        if decision_data.decision == UserDecision.WAIT:
            raise ValueError("WAIT is not a decision")
        if decision_data.decision != UserDecision.APPROVE and not decision_data.additional_prompt:
            raise ValueError(f"{decision_data.decision} needs text (feedback, window, technique)")
        if decision_data.decision in TRY_AGAIN and self.case.drafts >= MAX_DRAFTS:
            raise ValueError(f"Draft limit ({MAX_DRAFTS}) reached: approve or reject")

    # Query = read-only peek at live state. It never changes the workflow or its history.
    @workflow.query
    def get_status(self) -> CaseStatus:
        return self.case

    @workflow.run
    async def run(self, input: CaseInput) -> CaseStatus:
        self.case.alert_id = input.alert_id
        self._set_status("NEW")
        self._log("system", "Case opened")

        # 1. Gather facts. Flaky Splunk -> retried. A malformed alert -> non-retryable, fail fast.
        try:
            alert = await workflow.execute_activity(fetch_alert, input.alert_id, **QUICK)
        # Whether to retry is DECLARED, not coded: RETRY plus the activity's non_retryable error.
        # Outages are retried for us; we only get here once retrying is over (bad input).
        # This except decides the BUSINESS response: close the case as INVALID, cleanly,
        # instead of letting the workflow fail red.
        except ActivityError as err:
            return await self._finish("INVALID", str(err.cause))
        triage = await workflow.execute_activity(ai_triage, alert, **QUICK)
        self.case.severity = triage.severity
        workflow.upsert_search_attributes([SEVERITY.value_set(triage.severity)])
        self._set_status("TRIAGED")
        self._log("ai", f"Triaged as {triage.severity}")

        # 2. Decide: low severity closes itself, no human needed.
        if triage.severity == "low":
            return await self._finish("CLOSED", triage.summary)

        # 3. Slow investigation. Heartbeats let Temporal spot a dead worker fast.
        self._set_status("INVESTIGATING")
        self.case.findings = await workflow.execute_activity(
            ai_investigate,
            alert,
            start_to_close_timeout=timedelta(minutes=2),
            heartbeat_timeout=timedelta(seconds=5),
            retry_policy=RETRY,
        )
        self._log("ai", "Investigation finished")
        facts = [f"Summary: {triage.summary}", f"Investigation: {self.case.findings}"]
        instructions: list[str] = []
        label = "initial draft by LLM"

        # 4. Draft -> PDF -> wait for the analyst -> maybe loop with feedback.
        continue_user_input_loop = True
        while continue_user_input_loop:
            self.case.drafts += 1
            self._set_status("DRAFTING")
            prompt = f"Write a short SOC incident report for {alert.host}.\nFACTS:\n"
            prompt += "\n\n".join(facts)
            for note in instructions:
                prompt += f"\n\nAdditional instructions: {note}"
            self.case.report = await workflow.execute_activity(
                llm_call, LLMCallInput(prompt=prompt), **QUICK
            )
            pdf_name = f"reports/{workflow.info().workflow_id}-draft-{self.case.drafts}.pdf"
            self.case.pdf = await workflow.execute_activity(
                create_pdf, PDFGenerationInput(self.case.report, pdf_name), **QUICK
            )
            self.case.history.append(
                {"n": self.case.drafts, "label": label, "text": self.case.report}
            )
            self._log("llm", f"Draft {self.case.drafts} ready ({label})")

            # Human in the loop: wait for a Signal (or Update), but not forever.
            self._set_status("PENDING_REVIEW")
            await workflow.execute_activity(save_case, self.case, **QUICK)  # system of record
            timeout = timedelta(seconds=input.review_timeout_seconds)
            self.case.review_deadline = (workflow.now() + timeout).isoformat()
            try:
                await workflow.wait_condition(
                    lambda: self._user_decision.decision != UserDecision.WAIT, timeout=timeout
                )
            except TimeoutError:  # server-side timer fired: nobody decided in time
                return await self._finish("ESCALATED", "No analyst decision in time")
            user_decision = self._user_decision
            self._user_decision = UserDecisionSignal(decision=UserDecision.WAIT)  # next round
            self.case.review_deadline = ""
            what, arg = user_decision.decision.lower(), user_decision.additional_prompt
            self._log(user_decision.analyst, f"Decision: {what} {arg}".strip())

            if user_decision.decision == UserDecision.APPROVE:
                continue_user_input_loop = False
            elif user_decision.decision == UserDecision.REJECT:
                return await self._finish("REJECTED", arg)
            elif self.case.drafts >= MAX_DRAFTS:
                return await self._finish("ESCALATED", f"{MAX_DRAFTS} drafts without approval")
            elif user_decision.decision == UserDecision.REWRITE:
                instructions.append(arg)
                label = f'rewrite by {user_decision.analyst}: "{arg}"'
            else:  # WIDEN or LENS: run a (mocked) tool, add its finding, redraft
                self._set_status("INVESTIGATING")
                result = await workflow.execute_activity(
                    run_tool, ToolCall(what, alert.host, arg), **QUICK
                )
                self.case.tools.append(result)
                facts.append(result.finding)
                label = f"{what} {arg} by {user_decision.analyst}"
                self._log("splunk", f"Tool {what} {arg}: {len(result.rows)} results")

        # 5. Contain, then file exactly one ticket. A saga: if filing fails for good
        #    (non-retryable), undo the containment steps in reverse order (compensation).
        wf_id, undo = workflow.info().workflow_id, []
        try:
            self._set_status("CONTAINING")
            for action, target in [("isolate host", alert.host), ("disable user", alert.user)]:
                step = Containment(f"{wf_id}-{action.replace(' ', '-')}", action, target)
                await workflow.execute_activity(contain, step, **QUICK)
                undo.append(step)
                self._log("soar", f"Containment: {action} {target}")
            self._set_status("FILING")
            self.case.ticket_id = await workflow.execute_activity(
                submit_to_soar, args=[f"{wf_id}-soar", self.case.report, self.case.pdf], **QUICK
            )
        # Same split: retrying is declared (RETRY; a 4xx from SOAR is non_retryable).
        # Once filing has failed for good, the business response is ours: compensate.
        # Undo the containment and end as ROLLED_BACK instead of failing the workflow.
        except ActivityError as err:
            self._set_status("ROLLING_BACK")
            for step in reversed(undo):
                await workflow.execute_activity(undo_containment, step, **QUICK)
                self._log("soar", f"Compensation: undo {step.action} {step.target}")
            return await self._finish("ROLLED_BACK", f"Filing failed: {err.cause}")
        self._log("soar", f"Ticket {self.case.ticket_id} filed")
        return await self._finish("FILED", f"Approved after {self.case.drafts} draft(s)")

    def _log(self, who: str, what: str) -> None:
        """Audit trail entry. workflow.now() is replay-safe (never use datetime.now here)."""
        self.case.audit.append({"when": workflow.now().isoformat(), "who": who, "what": what})

    def _set_status(self, status: str) -> None:
        self.case.status = status
        workflow.upsert_search_attributes([CASE_STATUS.value_set(status)])

    async def _finish(self, status: str, note: str) -> CaseStatus:
        """Decision made: show e.g. CLOSING, save the final record, and only then show CLOSED."""
        self._set_status(FINISHING[status])
        self.case.note, self.case.review_deadline = note, ""
        self._log("system", f"Closed as {status}: {note}")
        final = dataclasses.replace(self.case, status=status)  # the DB row gets the final stage
        await workflow.execute_activity(save_case, final, **QUICK)
        self._set_status(status)
        return self.case
