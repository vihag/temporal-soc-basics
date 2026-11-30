"""Start (or reconnect to) a case, then act as the analyst. Mirrors the tutorial's starter.py."""

import asyncio
import os

from temporalio.client import Client
from temporalio.common import WorkflowIDConflictPolicy

from models import TASK_QUEUE, CaseInput, UserDecision, UserDecisionSignal, workflow_id
from workflow import CaseWorkflow

# What each choice asks for, if anything (None = no extra input).
CHOICES = {
    "approve": None,
    "reject": "Reason for rejecting: ",
    "rewrite": "Feedback for the report: ",
    "widen": "Hours to search (e.g. 72): ",
    "lens": "MITRE technique ids (e.g. T1078,T1110): ",
}


async def main() -> None:
    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))

    print("Welcome to the SOC case desk!")
    alert_id = input("Enter an alert id (fp-... = false positive), or an existing one: ").strip()
    alert_id = alert_id or "a-101"
    timeout = int(os.environ.get("REVIEW_TIMEOUT_SECONDS", "120"))

    handle = await client.start_workflow(
        CaseWorkflow.run,
        CaseInput(alert_id, timeout),
        id=workflow_id(alert_id),
        task_queue=TASK_QUEUE,
        # Same alert id while the case is running -> reconnect, never a second case.
        id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
    )
    print(f"Workflow ID: {handle.id}, RunID {handle.result_run_id}")
    print(f"Watch it at http://localhost:8233/namespaces/default/workflows/{handle.id}")

    await send_user_decision_signal(client, handle.id)
    result = await handle.result()
    print(f"Result: {result.status}  ticket={result.ticket_id}  note={result.note}")


async def query_case(client: Client, wf_id: str) -> None:
    handle = client.get_workflow_handle(wf_id)
    try:
        case = await handle.query(CaseWorkflow.get_status)
        print(f"{case.status}  drafts={case.drafts}  pdf={case.pdf}")
        print(case.report or "Report: not yet available")
    except Exception as e:  # e.g. no worker running to answer
        print(f"Query failed: {e}")


async def send_user_decision_signal(client: Client, wf_id: str) -> None:
    handle = client.get_workflow_handle(wf_id)
    while True:
        print("\n" + "=" * 50)
        print("Type 'query' to see the case and latest draft. When a draft is ready:")
        print("approve | reject | rewrite (feedback) | widen (more hours) | lens (MITRE ids)")
        print("=" * 50)
        decision = input("Your decision: ").strip().lower()

        if decision == "query":
            await query_case(client, wf_id)
        elif decision in CHOICES:
            question = CHOICES[decision]
            text = input(question).strip() if question else ""
            signal_data = UserDecisionSignal(UserDecision(decision.upper()), text)
            try:
                await handle.signal(CaseWorkflow.user_decision_signal, signal_data)
            except Exception as e:  # e.g. the case already finished (escalated)
                print(f"Signal failed: {e}")
                break
            print(f"Signal sent: {decision}")
            if decision in ("approve", "reject"):
                break
        else:
            print("Please enter query, approve, reject, rewrite, widen or lens")


if __name__ == "__main__":
    asyncio.run(main())
