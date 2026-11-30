"""Mock LLM provider: deterministic triage and report drafts. Free and predictable."""

import os
import time

from fastapi import FastAPI

app = FastAPI()
DELAY = float(os.getenv("LLM_DELAY_SECONDS", "4"))  # "thinking" time, so DRAFTING is visible


@app.post("/triage")
def triage(alert: dict):
    if alert["rule"].startswith("benign"):
        return {"severity": "low", "summary": f"{alert['rule']} on {alert['host']}: known admin."}
    return {"severity": "high", "summary": f"{alert['rule']} on {alert['host']}: likely intrusion."}


@app.post("/draft")
def draft(body: dict):
    """Turn the prompt's facts and any analyst feedback into a report."""
    time.sleep(DELAY)
    facts, *feedback = body["prompt"].split("Additional instructions:")
    title, _, facts = facts.partition("FACTS:")
    host = title.split(" for ")[-1].strip(" .\n")
    wishes = " ".join(feedback).lower()
    parts = [f"Incident report: {host}"]
    if "executive" in wishes:
        parts.append(
            f"Executive summary: {host} ran a malicious Office macro that launched PowerShell"
            " and contacted a known attacker server. Risk is high. Isolate the host now."
        )
    parts += [f.strip() for f in facts.strip().split("\n\n")]
    parts.append("Recommended action: isolate the host and block the C2 IP.")
    if "containment" in wishes:
        parts.append(
            "Containment steps:\n1. Isolate the host in EDR\n2. Block 203.0.113.7 at proxy"
            " and firewall\n3. Reset j.doe's password and sessions\n4. Hunt for the macro hash"
        )
    if feedback:
        parts.append("Analyst feedback addressed: " + "; ".join(f.strip() for f in feedback))
    return {"text": "\n\n".join(parts)}
