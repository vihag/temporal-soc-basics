"""The worker: a process that runs our workflow and activity code.

Temporal hands it work from the task queue. Kill it any time; start it again
and in-flight cases carry on.
"""

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from activities import ai_investigate, ai_triage, fetch_alert, submit_to_soar
from shared import TASK_QUEUE
from workflows import CaseWorkflow


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    client = await Client.connect("localhost:7233")
    worker = Worker(
        client,
        task_queue=TASK_QUEUE,
        workflows=[CaseWorkflow],
        activities=[fetch_alert, ai_triage, ai_investigate, submit_to_soar],
    )
    print(f"Worker listening on task queue '{TASK_QUEUE}'. Ctrl+C to stop.")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
