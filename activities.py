"""Activities DO things: call Splunk, call an LLM, write a PDF, file a SOAR ticket.

Anything slow, flaky or touching the outside world lives here, never in the workflow.
Temporal retries these for us; we write zero retry loops.
By default everything is fake and free. Set LLM_MODEL + LLM_API_KEY for a real LLM.
"""

import asyncio
import json
import os
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from temporalio import activity

from models import Alert, LLMCallInput, PDFGenerationInput, ToolCall, Triage

LLM_MODEL = os.getenv("LLM_MODEL", "")  # e.g. "openai/gpt-4o-mini"; empty = fake LLM
LLM_API_KEY = os.getenv("LLM_API_KEY", "")


@activity.defn
async def fetch_alert(alert_id: str) -> Alert:
    """Pretend to read the alert from Splunk. The first N attempts time out."""
    failures = int(os.environ.get("FLAKY_FETCH_FAILURES", "2"))
    attempt = activity.info().attempt  # 1, 2, 3... Temporal counts for us
    if attempt <= failures:
        activity.logger.warning(f"Splunk timeout (attempt {attempt})")
        raise RuntimeError(f"Splunk timed out on attempt {attempt}")
    rule = "benign-admin-login" if alert_id.startswith("fp-") else "suspicious-powershell"
    return Alert(alert_id=alert_id, rule=rule, host=f"host-{alert_id[-3:]}")


@activity.defn
async def ai_triage(alert: Alert) -> Triage:
    """Fake 'AI' triage: a fixed rule instead of a model."""
    if alert.rule.startswith("benign"):
        return Triage("low", f"{alert.rule} on {alert.host}: known admin activity")
    return Triage("high", f"{alert.rule} on {alert.host}: possible intrusion")


@activity.defn
async def ai_investigate(alert: Alert) -> str:
    """Fake slow investigation. Kill the worker while this runs to test durability."""
    seconds = int(os.environ.get("INVESTIGATE_SECONDS", "10"))
    for i in range(seconds):
        activity.heartbeat(i)  # "still alive"; if heartbeats stop, Temporal retries elsewhere
        await asyncio.sleep(1)
    return f"{alert.host}: encoded PowerShell spawned by Office macro, 1 outbound C2 IP"


# Mocked investigation tools. Deterministic, so the extra finding is easy to spot in the PDF.
TOOLS = {
    "widen": lambda host, hours: f"{hours}h Splunk search on {host}: same C2 IP seen 3 days ago",
    "lens": lambda host, ids: f"MITRE {ids} hunt on {host}: 14 failed logins then 1 success",
}


@activity.defn
async def run_tool(call: ToolCall) -> str:
    """Run one investigation tool (fake Splunk / MITRE hunt) and return a new finding."""
    activity.logger.info(f"Tool {call.tool} {call.arg} on {call.host}")
    return TOOLS[call.tool](call.host, call.arg)


@activity.defn
def llm_call(input: LLMCallInput) -> str:
    """Draft the incident report. Same shape as the tutorial's llm_call (LiteLLM)."""
    if LLM_MODEL:  # real mode: pip install litellm
        from litellm import completion

        response = completion(
            model=LLM_MODEL,
            api_key=LLM_API_KEY,
            messages=[{"content": input.prompt, "role": "user"}],
        )
        return response["choices"][0]["message"]["content"]
    # Fake mode: a fixed template that echoes the facts and any analyst feedback.
    facts, _, feedback = input.prompt.partition("Additional instructions:")
    report = "Incident report\n\n" + facts.split("FACTS:")[-1].strip()
    report += "\n\nRecommended action: isolate the host and block the C2 IP."
    if feedback:
        notes = " ".join(feedback.replace("Additional instructions:", ";").split())
        report += "\n\nAnalyst feedback addressed: " + notes
    return report


@activity.defn
def create_pdf(input: PDFGenerationInput) -> str:
    """Write the report to a PDF with reportlab, like the tutorial's create_pdf."""
    Path(input.filename).parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    story = [Paragraph("SOC Incident Report", styles["Title"]), Spacer(1, 12)]
    for para in input.content.split("\n\n"):
        if para.strip():
            story += [Paragraph(para.strip(), styles["Normal"]), Spacer(1, 8)]
    SimpleDocTemplate(input.filename, pagesize=letter).build(story)
    return input.filename


# ---- A tiny fake SOAR: a JSON file of tickets keyed by idempotency key ----


@activity.defn
async def submit_to_soar(idempotency_key: str, summary: str, pdf: str) -> str:
    """File a ticket. Safe to retry: the same key always returns the same ticket."""
    path = Path(os.environ.get("SOAR_FILE", "soar_tickets.json"))
    tickets = json.loads(path.read_text()) if path.exists() else {}
    if idempotency_key in tickets:  # the SOAR-side dedupe a real API would do
        activity.logger.info(f"Duplicate submit for {idempotency_key}, reusing ticket")
        return tickets[idempotency_key]["ticket_id"]
    ticket_id = f"SOAR-{len(tickets) + 1:04d}"
    tickets[idempotency_key] = {"ticket_id": ticket_id, "summary": summary, "pdf": pdf}
    path.write_text(json.dumps(tickets, indent=2))
    # Demo switch: ticket filed, but the reply is "lost", so Temporal retries.
    if os.environ.get("SOAR_LOSE_REPLY") == "1" and activity.info().attempt == 1:
        raise RuntimeError("Network dropped after the ticket was filed")
    return ticket_id


ACTIVITIES = [
    fetch_alert,
    ai_triage,
    ai_investigate,
    run_tool,
    llm_call,
    create_pdf,
    submit_to_soar,
]
