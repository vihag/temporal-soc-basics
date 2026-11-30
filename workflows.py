"""The workflow DECIDES: what happens next, in what order, and who must approve.

It does no I/O itself. It only calls activities, waits, and keeps state.
Temporal records every step in the event history, so if the worker dies the
workflow is replayed from that history and carries on where it left off.
"""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities import ai_investigate, ai_triage, fetch_alert, submit_to_soar
    from shared import CaseInput, CaseStatus, Decision

# Retries are configuration, not code: wait 1s, then 2s, 4s... give up after 5 tries.
RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_attempts=5)


@workflow.defn
class CaseWorkflow:
    def __init__(self) -> None:
        self.case = CaseStatus(alert_id="", status="NEW")
        self.decision: Decision | None = None

    @workflow.run
    async def run(self, inp: CaseInput) -> CaseStatus:
        self.case.alert_id = inp.alert_id
        quick = {"start_to_close_timeout": timedelta(seconds=10), "retry_policy": RETRY}

        # 1. Gather facts (flaky Splunk -> Temporal retries it).
        alert = await workflow.execute_activity(fetch_alert, inp.alert_id, **quick)
        triage = await workflow.execute_activity(ai_triage, alert, **quick)
        self.case.severity = triage.severity
        self.case.status = "TRIAGED"

        # 2. Decide: low severity closes itself, no human needed.
        if triage.severity == "low":
            self.case.status, self.case.note = "CLOSED", triage.summary
            return self.case

        # 3. Slow investigation. Heartbeats let Temporal spot a dead worker fast.
        self.case.status = "INVESTIGATING"
        self.case.findings = await workflow.execute_activity(
            ai_investigate,
            alert,
            start_to_close_timeout=timedelta(minutes=2),
            heartbeat_timeout=timedelta(seconds=3),
            retry_policy=RETRY,
        )

        # 4. Human in the loop: wait for an analyst, but not forever.
        self.case.status = "PENDING_APPROVAL"
        try:
            await workflow.wait_condition(
                lambda: self.decision is not None,
                timeout=timedelta(seconds=inp.approval_timeout_seconds),
            )
        except TimeoutError:
            self.case.status, self.case.note = "ESCALATED", "No analyst decision in time"
            return self.case

        assert self.decision is not None
        if not self.decision.approve:
            self.case.status = "REJECTED"
            self.case.note = f"{self.decision.analyst}: {self.decision.reason}"
            return self.case

        # 5. File exactly one ticket. The key is stable across retries and replays.
        key = f"{workflow.info().workflow_id}-soar"
        self.case.ticket_id = await workflow.execute_activity(
            submit_to_soar, args=[key, self.case.findings], **quick
        )
        self.case.status = "FILED"
        self.case.note = f"Approved by {self.decision.analyst}"
        return self.case

    # Update = a request the workflow answers (unlike a fire-and-forget Signal).
    @workflow.update
    def decide(self, decision: Decision) -> str:
        self.decision = decision
        return "approved" if decision.approve else "rejected"

    # Validator runs BEFORE the update is recorded: bad requests never touch history.
    @decide.validator
    def check_decision(self, decision: Decision) -> None:
        if self.case.status != "PENDING_APPROVAL":
            raise ValueError(f"Case is {self.case.status}, not waiting for a decision")
        if not decision.analyst:
            raise ValueError("Analyst name is required")
        if not decision.approve and not decision.reason:
            raise ValueError("A rejection needs a reason")

    # Query = read-only peek at live state. It can never change the workflow.
    @workflow.query
    def get_status(self) -> CaseStatus:
        return self.case
