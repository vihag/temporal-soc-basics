"""SOC console: one HTML page + a tiny API over the Temporal client and the Docker socket."""

import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import docker
import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from temporalio.client import Client

from models import TASK_QUEUE, CaseInput, UserDecision, UserDecisionSignal, workflow_id
from workflow import CaseWorkflow

app = FastAPI()
REPORTS = Path("reports")
REPORTS.mkdir(exist_ok=True)
app.mount("/reports", StaticFiles(directory=REPORTS), name="reports")
PROJECT = os.getenv("COMPOSE_PROJECT", "soc-basics")
CHAOS_TARGETS = ["mock-llm", "mock-splunk", "mock-soar", "worker"]
# scenario -> (alert id prefix, review timeout in seconds)
SCENARIOS = {"benign": ("fp", 120), "critical": ("crit", 900), "interactive": ("int", 180)}
_client: Client | None = None
since = "1970-01-01T00:00:00Z"  # "Reset everything" hides older cases from the list


async def temporal() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    return _client


def container(service: str):
    labels = [f"com.docker.compose.project={PROJECT}", f"com.docker.compose.service={service}"]
    return docker.from_env().containers.list(all=True, filters={"label": labels})[0]


@app.get("/")
def index():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/api/cases")
async def cases():
    client, rows = await temporal(), []
    query = f'WorkflowType="CaseWorkflow" AND StartTime > "{since}"'
    async for wf in client.list_workflows(query, limit=15):
        row = {
            "id": wf.id,
            "run": wf.status.name if wf.status else "",
            "started": str(wf.start_time),
        }
        try:  # live state from the workflow itself (needs a worker to answer)
            handle = client.get_workflow_handle(wf.id)
            case = await handle.query(CaseWorkflow.get_status, rpc_timeout=timedelta(seconds=1))
            row.update(case.__dict__)
        except Exception:
            row["status"] = "(no worker to answer query)"
        rows.append(row)
    return rows


@app.get("/api/cases/{wf_id}/pending")
async def pending(wf_id: str):
    """Activities in flight right now, with attempt number and last error: retries made visible."""
    desc = await (await temporal()).get_workflow_handle(wf_id).describe()
    return [
        {
            "activity": p.activity_type.name,
            "attempt": p.attempt,
            "last_error": p.last_failure.message if p.HasField("last_failure") else "",
        }
        for p in desc.raw_description.pending_activities
    ]


@app.post("/api/cases/{wf_id}/signal")
async def signal(wf_id: str, body: dict):
    data = UserDecisionSignal(UserDecision(body["decision"]), body.get("text", ""))
    await (
        (await temporal())
        .get_workflow_handle(wf_id)
        .signal(CaseWorkflow.user_decision_signal, data)
    )
    return {"ok": True}


@app.post("/api/scenario/{name}")
async def scenario(name: str):
    prefix, timeout = SCENARIOS[name]
    alert_id = f"{prefix}-{int(time.time()) % 100000}"
    await (await temporal()).start_workflow(
        CaseWorkflow.run,
        CaseInput(alert_id, timeout),
        id=workflow_id(alert_id),
        task_queue=TASK_QUEUE,
    )
    return {"id": workflow_id(alert_id)}


@app.get("/api/services")
def services():
    return {s: container(s).status for s in CHAOS_TARGETS}


@app.post("/api/chaos/{service}/{action}")
def chaos(service: str, action: str):
    c = container(service)
    if action == "stop":
        c.kill()  # like pulling the plug: no graceful shutdown
    else:
        c.start()
    return {service: action}


@app.post("/api/chaos/soar-lose-reply")
def soar_lose_reply():
    return httpx.post(f"{os.getenv('SOAR_URL')}/chaos/lose-next-reply").json()


@app.post("/api/reset")
async def reset():
    global since
    for s in CHAOS_TARGETS:
        if container(s).status != "running":
            container(s).start()
    client = await temporal()
    async for wf in client.list_workflows(
        'WorkflowType="CaseWorkflow" AND ExecutionStatus="Running"'
    ):
        await client.get_workflow_handle(wf.id).terminate("console reset")
    for url in (os.getenv("SOAR_URL"), os.getenv("SPLUNK_URL")):
        for _ in range(20):  # the service may still be starting up
            try:
                httpx.post(f"{url}/reset").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.5)
    for pdf in REPORTS.glob("*.pdf"):
        pdf.unlink()
    since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"ok": True}
