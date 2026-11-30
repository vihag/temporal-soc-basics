"""The workflow DECIDES: what happens next, in what order, and who must approve.

It does no I/O itself. It only calls activities, waits, and keeps state.
Temporal records every step in the event history, so if the worker dies the
workflow is replayed from that history and carries on where it left off.
The review loop mirrors GenerateReportWorkflow in Temporal's durable-AI tutorial.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities import (
        ai_investigate,
        ai_triage,
        create_pdf,
        fetch_alert,
        llm_call,
        run_tool,
        save_case,
        submit_to_soar,
    )
    from models import (
        MAX_DRAFTS,
        CaseInput,
        CaseStatus,
        LLMCallInput,
        PDFGenerationInput,
        ToolCall,
        UserDecision,
        UserDecisionSignal,
    )

# Retries are configuration, not code: wait 1s, 2s, 4s... then every 10s until the service is back.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(seconds=10))
QUICK = {"start_to_close_timeout": timedelta(seconds=15), "retry_policy": RETRY}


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

    # Query = read-only peek at live state. It never changes the workflow or its history.
    @workflow.query
    def get_status(self) -> CaseStatus:
        return self.case

    @workflow.run
    async def run(self, input: CaseInput) -> CaseStatus:
        self.case.alert_id = input.alert_id
        self._log("system", "Case opened")

        # 1. Gather facts (flaky Splunk -> Temporal retries it).
        alert = await workflow.execute_activity(fetch_alert, input.alert_id, **QUICK)
        triage = await workflow.execute_activity(ai_triage, alert, **QUICK)
        self.case.severity, self.case.status = triage.severity, "TRIAGED"
        self._log("ai", f"Triaged as {triage.severity}")

        # 2. Decide: low severity closes itself, no human needed.
        if triage.severity == "low":
            return await self._finish("CLOSED", triage.summary)

        # 3. Slow investigation. Heartbeats let Temporal spot a dead worker fast.
        self.case.status = "INVESTIGATING"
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
            self.case.status, self.case.drafts = "DRAFTING", self.case.drafts + 1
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

            # Human in the loop: wait for a Signal, but not forever.
            self.case.status = "PENDING_REVIEW"
            await workflow.execute_activity(save_case, self.case, **QUICK)  # system of record
            timeout = timedelta(seconds=input.review_timeout_seconds)
            self.case.review_deadline = (workflow.now() + timeout).isoformat()
            try:
                await workflow.wait_condition(
                    lambda: self._user_decision.decision != UserDecision.WAIT, timeout=timeout
                )
            except TimeoutError:
                return await self._finish("ESCALATED", "No analyst decision in time")
            user_decision = self._user_decision
            self._user_decision = UserDecisionSignal(decision=UserDecision.WAIT)  # next round
            self.case.review_deadline = ""
            what, arg = user_decision.decision.lower(), user_decision.additional_prompt
            self._log(user_decision.analyst, f"Signal: {what} {arg}".strip())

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
                self.case.status = "INVESTIGATING"
                result = await workflow.execute_activity(
                    run_tool, ToolCall(what, alert.host, arg), **QUICK
                )
                self.case.tools.append(result)
                facts.append(result.finding)
                label = f"{what} {arg} by {user_decision.analyst}"
                self._log("splunk", f"Tool {what} {arg}: {len(result.rows)} results")

        # 5. File exactly one ticket. The key is stable across retries and replays.
        self.case.status = "FILING"
        key = f"{workflow.info().workflow_id}-soar"
        self.case.ticket_id = await workflow.execute_activity(
            submit_to_soar, args=[key, self.case.report, self.case.pdf], **QUICK
        )
        self._log("soar", f"Ticket {self.case.ticket_id} filed")
        return await self._finish("FILED", f"Approved after {self.case.drafts} draft(s)")

    def _log(self, who: str, what: str) -> None:
        """Audit trail entry. workflow.now() is replay-safe (never use datetime.now here)."""
        self.case.audit.append({"when": workflow.now().isoformat(), "who": who, "what": what})

    async def _finish(self, status: str, note: str) -> CaseStatus:
        self.case.status, self.case.note, self.case.review_deadline = status, note, ""
        self._log("system", f"Closed as {status}: {note}")
        await workflow.execute_activity(save_case, self.case, **QUICK)  # final disposition
        return self.case
