"""SOC console: a static page + a tiny API over the Temporal client, the Docker socket,
the mock SOAR and the app database. Demo tooling only: the workflow core doesn't need it."""

import dataclasses
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import docker
import httpx
import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from temporalio.client import Client, WorkflowUpdateFailedError

from models import TASK_QUEUE, CaseInput, UserDecision, UserDecisionSignal, workflow_id
from workflow import CASE_STATUS, CaseWorkflow

app = FastAPI()
STATIC = Path(__file__).with_name("static")
REPORTS = Path("reports")
REPORTS.mkdir(exist_ok=True)
app.mount("/reports", StaticFiles(directory=REPORTS), name="reports")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
PROJECT = os.getenv("COMPOSE_PROJECT", "soc-basics")
SOAR_URL, SPLUNK_URL = os.getenv("SOAR_URL", ""), os.getenv("SPLUNK_URL", "")
DB_URL = os.getenv("DB_URL", "")
CHAOS_TARGETS = ["mock-llm", "mock-splunk", "mock-soar", "postgres", "worker"]
# scenario -> (alert id prefix, review timeout in seconds)
SCENARIOS = {
    "benign": ("fp", 1800),
    "critical": ("crit", 1800),
    "interactive": ("int", 1800),
    "escalation": ("esc", 45),
    "malformed": ("bad", 1800),
}
QUERY_TIMEOUT = timedelta(seconds=1)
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
    return FileResponse(STATIC / "index.html")


@app.get("/api/meta")
def meta():
    return {"ui_port": os.getenv("UI_PORT", "8233")}


@app.get("/api/cases")
async def cases():
    client, rows = await temporal(), []
    query = f'WorkflowType="CaseWorkflow" AND StartTime > "{since}"'
    async for wf in client.list_workflows(query, limit=15):
        row = {"id": wf.id, "run": wf.status.name if wf.status else ""}
        try:  # live state from the workflow itself (needs a worker to answer)
            case = await client.get_workflow_handle(wf.id).query(
                CaseWorkflow.get_status, rpc_timeout=QUERY_TIMEOUT
            )
            row |= {"status": case.status, "drafts": case.drafts, "deadline": case.review_deadline}
        except Exception:
            # No worker to answer: fall back to the search attribute, kept by the server.
            row |= {"status": wf.typed_search_attributes.get(CASE_STATUS, "?"), "no_worker": True}
        rows.append(row)
    return rows


@app.get("/api/cases/{wf_id}")
async def case_detail(wf_id: str):
    """Full case state (query) + activities in flight with attempt and last error."""
    handle = (await temporal()).get_workflow_handle(wf_id)
    desc = await handle.describe()
    pending = [
        {
            "activity": p.activity_type.name,
            "attempt": p.attempt,
            "last_error": p.last_failure.message if p.HasField("last_failure") else "",
        }
        for p in desc.raw_description.pending_activities
    ]
    try:
        case = dataclasses.asdict(
            await handle.query(CaseWorkflow.get_status, rpc_timeout=QUERY_TIMEOUT)
        )
    except Exception:
        case = {"status": "NO WORKER"}
    return {"id": wf_id, "run": desc.status.name if desc.status else "", "pending": pending, **case}


@app.post("/api/cases/{wf_id}/signal")
async def signal(wf_id: str, body: dict):
    data = UserDecisionSignal(UserDecision(body["decision"]), body.get("text", ""), "analyst")
    handle = (await temporal()).get_workflow_handle(wf_id)
    await handle.signal(CaseWorkflow.user_decision_signal, data)
    return {"ok": True}


@app.post("/api/cases/{wf_id}/update")
async def update(wf_id: str, body: dict):
    """Same decision, sent as an Update: validated first, and we wait for the answer."""
    data = UserDecisionSignal(UserDecision(body["decision"]), body.get("text", ""), "analyst")
    handle = (await temporal()).get_workflow_handle(wf_id)
    try:
        result = await handle.execute_update(
            CaseWorkflow.decide, data, rpc_timeout=timedelta(seconds=20)
        )
    except WorkflowUpdateFailedError as e:
        raise HTTPException(409, f"Rejected by validator: {e.cause.message}") from None
    return {"result": result}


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
    return httpx.post(f"{SOAR_URL}/chaos/lose-next-reply").json()


@app.post("/api/chaos/soar-reject")
def soar_reject():
    return httpx.post(f"{SOAR_URL}/chaos/reject-next").json()


@app.get("/api/records")
def records():
    """What the outside systems hold: SOAR tickets and the app database rows."""
    out: dict = {"tickets": {}, "containment": {}, "db": [], "errors": []}
    try:
        out["tickets"] = httpx.get(f"{SOAR_URL}/tickets", timeout=2).json()
        out["containment"] = httpx.get(f"{SOAR_URL}/containment", timeout=2).json()
    except Exception as e:
        out["errors"].append(f"SOAR: {e}")
    try:
        with psycopg.connect(DB_URL, connect_timeout=2) as db:
            out["db"] = [
                {
                    "workflow_id": r[0],
                    "status": r[1],
                    "drafts": r[2],
                    "ticket_id": r[3],
                    "updated": str(r[4]),
                }
                for r in db.execute(
                    "SELECT workflow_id, status, drafts, ticket_id, updated_at"
                    " FROM cases ORDER BY updated_at DESC"
                )
            ]
    except psycopg.errors.UndefinedTable:
        pass  # no case saved yet (or just reset)
    except Exception as e:
        out["errors"].append(f"Postgres: {str(e)[:80]}")
    return out


def retry(fn) -> None:
    for _ in range(40):  # the service may still be starting up
        try:
            return fn()
        except Exception:
            time.sleep(0.5)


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
    for url in (SOAR_URL, SPLUNK_URL):
        retry(lambda url=url: httpx.post(f"{url}/reset").raise_for_status())

    def clear_db():
        with psycopg.connect(DB_URL, connect_timeout=2) as db:
            db.execute("DROP TABLE IF EXISTS cases")

    retry(clear_db)
    for pdf in REPORTS.glob("*.pdf"):
        pdf.unlink()
    since = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"ok": True}
