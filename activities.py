"""Activities DO things: call Splunk, call an AI, file a SOAR ticket.

Anything slow, flaky or touching the outside world lives here, never in the workflow.
Temporal retries these for us; we write zero retry loops.
Everything here is fake and deterministic so the demo needs no real services.
"""

import asyncio
import json
import os
from pathlib import Path

from temporalio import activity

from shared import Alert, Triage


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
    """Fake 'AI' triage: a fixed rule instead of an LLM call."""
    if alert.rule.startswith("benign"):
        return Triage("low", f"{alert.rule} on {alert.host}: known admin activity")
    return Triage("high", f"{alert.rule} on {alert.host}: possible intrusion")


@activity.defn
async def ai_investigate(alert: Alert) -> str:
    """Fake slow 'AI' investigation. Kill the worker while this runs to test durability."""
    seconds = int(os.environ.get("INVESTIGATE_SECONDS", "10"))
    for i in range(seconds):
        activity.heartbeat(i)  # "still alive"; if heartbeats stop, Temporal retries elsewhere
        await asyncio.sleep(1)
    return f"{alert.host}: encoded PowerShell spawned by Office macro, 1 outbound C2 IP"


# ---- A tiny fake SOAR: a JSON file of tickets keyed by idempotency key ----


def _soar_file() -> Path:
    return Path(os.environ.get("SOAR_FILE", "soar_tickets.json"))


@activity.defn
async def submit_to_soar(idempotency_key: str, summary: str) -> str:
    """File a ticket. Safe to retry: the same key always returns the same ticket."""
    path = _soar_file()
    tickets = json.loads(path.read_text()) if path.exists() else {}
    if idempotency_key in tickets:  # the SOAR-side dedupe a real API would do
        activity.logger.info(f"Duplicate submit for {idempotency_key}, reusing ticket")
        return tickets[idempotency_key]["ticket_id"]
    ticket_id = f"SOAR-{len(tickets) + 1:04d}"
    tickets[idempotency_key] = {"ticket_id": ticket_id, "summary": summary}
    path.write_text(json.dumps(tickets, indent=2))
    # Demo switch: ticket filed, but the reply is "lost", so Temporal retries.
    if os.environ.get("SOAR_LOSE_REPLY") == "1" and activity.info().attempt == 1:
        raise RuntimeError("Network dropped after the ticket was filed")
    return ticket_id
