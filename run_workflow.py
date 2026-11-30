"""Tiny analyst CLI.

python run_workflow.py start   <alert_id>          start a case (use fp-... for a false positive)
python run_workflow.py status  <alert_id>          query the live case state
python run_workflow.py approve <alert_id> [name]   approve and file a SOAR ticket
python run_workflow.py reject  <alert_id> <reason> reject the case
python run_workflow.py result  <alert_id>          wait for the case to finish and print it
"""

import asyncio
import os
import sys

from temporalio.client import Client, WorkflowUpdateFailedError
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError

from shared import TASK_QUEUE, CaseInput, CaseStatus, Decision, workflow_id
from workflows import CaseWorkflow


async def main(cmd: str, alert_id: str, extra: list[str]) -> None:
    client = await Client.connect("localhost:7233")
    wf_id = workflow_id(alert_id)
    handle = client.get_workflow_handle_for(CaseWorkflow.run, wf_id)

    if cmd == "start":
        timeout = int(os.environ.get("APPROVAL_TIMEOUT_SECONDS", "120"))
        await client.start_workflow(
            CaseWorkflow.run,
            CaseInput(alert_id, timeout),
            id=wf_id,
            task_queue=TASK_QUEUE,
            # One case per alert, ever: starting the same alert twice is refused.
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
        print(f"Started {wf_id}  (UI: http://localhost:8233/namespaces/default/workflows/{wf_id})")
    elif cmd == "status":
        print(await handle.query(CaseWorkflow.get_status))
    elif cmd in ("approve", "reject"):
        if cmd == "approve":
            decision = Decision(True, extra[0] if extra else "analyst")
        else:
            decision = Decision(False, "analyst", " ".join(extra))
        try:
            print(await handle.execute_update(CaseWorkflow.decide, decision))
        except WorkflowUpdateFailedError as err:
            print(f"Refused: {err.cause}")
    elif cmd == "result":
        result: CaseStatus = await handle.result()
        print(result)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    try:
        asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
    except (RPCError, WorkflowAlreadyStartedError) as err:  # not found, finished, duplicate
        sys.exit(f"Temporal said: {err}")
