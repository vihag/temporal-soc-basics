"""Mock Splunk: alerts, investigation searches and the WIDEN / LENS tool searches."""

import os

from fastapi import FastAPI, HTTPException

app = FastAPI()
FLAKY = int(os.getenv("SPLUNK_FLAKY", "1"))  # first N fetches of each alert time out
attempts: dict[str, int] = {}

# Investigation step -> what that search finds. Other steps find nothing.
CLUES = {
    3: "Encoded PowerShell spawned by an Office macro.",
    9: "Outbound call to C2 IP 203.0.113.7.",
}


@app.get("/alerts/{alert_id}")
def get_alert(alert_id: str):
    attempts[alert_id] = attempts.get(alert_id, 0) + 1
    if attempts[alert_id] <= FLAKY:
        raise HTTPException(503, f"Splunk search timed out (try {attempts[alert_id]})")
    rule = "benign-admin-login" if alert_id.startswith("fp-") else "suspicious-powershell"
    return {"alert_id": alert_id, "rule": rule, "host": f"host-{alert_id[-3:]}"}


@app.post("/search")
def search(body: dict):
    clue = CLUES.get(body["step"])
    return {"hits": [f"{body['host']}: {clue}"] if clue else []}


@app.post("/tools/widen")
def widen(body: dict):
    return {"finding": f"{body['arg']}h search on {body['host']}: same C2 IP seen 3 days ago."}


@app.post("/tools/lens")
def lens(body: dict):
    return {"finding": f"MITRE {body['arg']} hunt on {body['host']}: 14 failed logins, 1 success."}


@app.post("/reset")
def reset():
    attempts.clear()
    return {"ok": True}
