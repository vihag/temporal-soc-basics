"""The worker: a process that runs our workflow and activity code.

Temporal hands it work from the task queue. Kill it any time; start it again
and in-flight cases carry on.
"""

import asyncio
import concurrent.futures
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from activities import ACTIVITIES
from models import TASK_QUEUE
from workflow import CaseWorkflow


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    client = await Client.connect("localhost:7233")
    # llm_call and create_pdf are plain (non-async) functions, so they run on threads.
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as activity_executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[CaseWorkflow],
            activities=ACTIVITIES,
            activity_executor=activity_executor,
        )
        print(f"Worker listening on task queue '{TASK_QUEUE}'. Ctrl+C to stop.")
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
