"""Activities DO things: they call the outside world (here: mock services over HTTP).

Anything slow, flaky or touching the network lives here, never in the workflow.
If a service is down the call fails, and Temporal retries it for us.
"""

import asyncio
import dataclasses
import json
import os
from pathlib import Path

import httpx
import psycopg
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from temporalio import activity
from temporalio.exceptions import ApplicationError

from models import (
    Alert,
    CaseStatus,
    Containment,
    LLMCallInput,
    PDFGenerationInput,
    ToolCall,
    ToolResult,
    Triage,
)

SPLUNK_URL = os.getenv("SPLUNK_URL", "http://localhost:8001")
LLM_URL = os.getenv("LLM_URL", "http://localhost:8002")
SOAR_URL = os.getenv("SOAR_URL", "http://localhost:8003")
DB_URL = os.getenv("DB_URL", "postgresql://soc:soc@localhost:5432/soc")
LLM_MODEL = os.getenv("LLM_MODEL", "")  # set (with LLM_API_KEY) to use a real LLM via LiteLLM
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
INVESTIGATE_STEPS = int(os.getenv("INVESTIGATE_STEPS", "15"))  # one Splunk search per second


async def call(method: str, url: str, **kwargs) -> dict:
    """One HTTP call. Service down or 5xx: raise, Temporal retries.
    4xx means the request itself is wrong: retrying can't fix it, so fail at once."""
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.request(method, url, **kwargs)
        if 400 <= response.status_code < 500:
            raise ApplicationError(
                f"{response.status_code}: {response.text}", type="Rejected", non_retryable=True
            )
        response.raise_for_status()
        return response.json()


@activity.defn
async def fetch_alert(alert_id: str) -> Alert:
    data = await call("GET", f"{SPLUNK_URL}/alerts/{alert_id}")
    if not data.get("host"):  # bad input: no retry will ever fix it
        raise ApplicationError(
            f"Malformed alert {alert_id}: no host field", type="MalformedAlert", non_retryable=True
        )
    return Alert(**data)


@activity.defn
async def ai_triage(alert: Alert) -> Triage:
    return Triage(**await call("POST", f"{LLM_URL}/triage", json=alert.__dict__))


@activity.defn
async def ai_investigate(alert: Alert) -> str:
    """Slow 'agentic' investigation: many small Splunk searches. Kill the worker mid-way!"""
    # On a retry, pick up from the last heartbeat checkpoint instead of starting over.
    start, hits = activity.info().heartbeat_details or (0, [])
    for step in range(start, INVESTIGATE_STEPS):
        activity.heartbeat(step, hits)  # "still alive" + checkpoint; silence = worker is dead
        result = await call("POST", f"{SPLUNK_URL}/search", json={"host": alert.host, "step": step})
        hits += result["hits"]
        await asyncio.sleep(1)
    return " ".join(hits)


@activity.defn
async def run_tool(tool: ToolCall) -> ToolResult:
    """WIDEN / LENS: one extra Splunk search with a wider window or a MITRE ATT&CK lens."""
    return ToolResult(**await call("POST", f"{SPLUNK_URL}/tools/{tool.tool}", json=tool.__dict__))


@activity.defn
async def llm_call(input: LLMCallInput) -> str:
    """Draft the incident report. Same shape as the tutorial's llm_call."""
    if LLM_MODEL:  # real mode: pip install litellm
        from litellm import acompletion

        response = await acompletion(
            model=LLM_MODEL,
            api_key=LLM_API_KEY,
            messages=[{"content": input.prompt, "role": "user"}],
        )
        return response["choices"][0]["message"]["content"]
    return (await call("POST", f"{LLM_URL}/draft", json={"prompt": input.prompt}))["text"]


@activity.defn
def create_pdf(input: PDFGenerationInput) -> str:
    """Write the report to a PDF with reportlab, like the tutorial's create_pdf."""
    Path(input.filename).parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    story = [Paragraph("SOC Incident Report", styles["Title"]), Spacer(1, 12)]
    for para in input.content.split("\n\n"):
        if para.strip():
            text = para.strip().replace("\n", "<br/>")
            story += [Paragraph(text, styles["Normal"]), Spacer(1, 8)]
    SimpleDocTemplate(input.filename, pagesize=letter).build(story)
    return input.filename


@activity.defn
async def submit_to_soar(idempotency_key: str, summary: str, pdf: str) -> str:
    """File a ticket. The SOAR dedupes on the key, so a retry never files twice."""
    body = {"idempotency_key": idempotency_key, "summary": summary, "pdf": pdf}
    return (await call("POST", f"{SOAR_URL}/tickets", json=body))["ticket_id"]


@activity.defn
async def contain(step: Containment) -> None:
    """Containment in SOAR (isolate host / disable user). Keyed, so a retry is harmless."""
    await call("POST", f"{SOAR_URL}/containment", json=step.__dict__)


@activity.defn
async def undo_containment(step: Containment) -> None:
    """Compensation: roll a containment step back (release host / re-enable user)."""
    await call("POST", f"{SOAR_URL}/containment/{step.key}/undo")


@activity.defn
async def save_case(case: CaseStatus) -> None:
    """Upsert the case into the SOC app's own Postgres. Same workflow id = same row: retry-safe."""
    async with await psycopg.AsyncConnection.connect(DB_URL, connect_timeout=5) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS cases (workflow_id TEXT PRIMARY KEY, status TEXT,"
            " drafts INT, ticket_id TEXT, record JSONB, updated_at TIMESTAMPTZ DEFAULT now())"
        )
        await db.execute(
            "INSERT INTO cases VALUES (%s, %s, %s, %s, %s, now()) ON CONFLICT (workflow_id)"
            " DO UPDATE SET status = EXCLUDED.status, drafts = EXCLUDED.drafts,"
            " ticket_id = EXCLUDED.ticket_id, record = EXCLUDED.record, updated_at = now()",
            (
                activity.info().workflow_id,
                case.status,
                case.drafts,
                case.ticket_id,
                json.dumps(dataclasses.asdict(case)),
            ),
        )


ACTIVITIES = [
    fetch_alert,
    ai_triage,
    ai_investigate,
    run_tool,
    llm_call,
    create_pdf,
    contain,
    submit_to_soar,
    undo_containment,
    save_case,
]
