"""Mock Splunk: alerts, investigation searches and the WIDEN / LENS tool searches.

All data is made up but fixed, so every demo run shows the same results.
"""

import os

from fastapi import FastAPI, HTTPException

app = FastAPI()
FLAKY = int(os.getenv("SPLUNK_FLAKY", "1"))  # first N fetches of each alert time out
attempts: dict[str, int] = {}
C2 = "203.0.113.7"

# Investigation step -> what that search finds. Other steps find nothing.
CLUES = {3: "Encoded PowerShell spawned by an Office macro.", 9: f"Outbound call to C2 IP {C2}."}

# WIDEN: related events, oldest first. A wider window reaches further back.
EVENTS = [  # (days ago, time, user, process, destination, count)
    (6, "02:10", "svc-backup", "rdpclip.exe", "10.0.4.21", 1),
    (5, "23:41", "j.doe", "outlook.exe", "mail.contoso.com", 3),
    (3, "09:14", "j.doe", "powershell.exe", C2, 2),
    (2, "17:02", "j.doe", "powershell.exe", C2, 5),
    (1, "11:30", "j.doe", "winword.exe", "cdn.invoice-docs.top", 1),
    (0, "08:55", "j.doe", "powershell.exe", C2, 9),
]
WINDOWS = {"24h": 1, "72h": 3, "7d": 7}

# LENS: MITRE ATT&CK technique -> (name, confidence, evidence lines)
LENSES = {
    "T1078": (
        "Valid Accounts",
        "medium",
        ["j.doe signed in from a new country at 08:51", "Token reused from 2 IPs within 4 minutes"],
    ),
    "T1110": (
        "Brute Force",
        "high",
        [
            "14 failed logins for j.doe from 198.51.100.23",
            "1 successful login right after, same source IP",
        ],
    ),
    "T1059.001": (
        "PowerShell",
        "high",
        [
            "powershell.exe -enc <base64> launched by winword.exe",
            "AMSI bypass string found in script block log",
        ],
    ),
    "T1021": (
        "Remote Services / RDP",
        "low",
        [
            "1 RDP session to 10.0.4.21 (svc-backup), 6 days ago",
            "No RDP from this host in the last 72h",
        ],
    ),
    "T1567": (
        "Exfiltration Over Web Service",
        "medium",
        ["38 MB uploaded to C2 over HTTPS", "Upload started 2 minutes after macro"],
    ),
}


@app.get("/alerts/{alert_id}")
def get_alert(alert_id: str):
    attempts[alert_id] = attempts.get(alert_id, 0) + 1
    if attempts[alert_id] <= FLAKY:
        raise HTTPException(503, f"Splunk search timed out (try {attempts[alert_id]})")
    if alert_id.startswith("bad-"):  # a broken detection rule: the alert has no host
        return {"alert_id": alert_id, "rule": "suspicious-powershell", "host": ""}
    rule = "benign-admin-login" if alert_id.startswith("fp-") else "suspicious-powershell"
    return {"alert_id": alert_id, "rule": rule, "host": f"host-{alert_id[-3:]}", "user": "j.doe"}


@app.post("/search")
def search(body: dict):
    clue = CLUES.get(body["step"])
    return {"hits": [f"{body['host']}: {clue}"] if clue else []}


@app.post("/tools/widen")
def widen(body: dict):
    window, host = body["arg"], body["host"]
    rows = [
        {"when": f"D-{d} {t}", "host": host, "user": u, "process": p, "dest": dest, "count": n}
        for d, t, u, p, dest, n in EVENTS
        if d < WINDOWS.get(window, 1)
    ]
    c2_rows = [r for r in rows if r["dest"] == C2]
    finding = f"Widened search ({window}): {len(rows)} related events on {host}."
    if c2_rows:
        hits = sum(r["count"] for r in c2_rows)
        finding += f" C2 {C2} first contacted {c2_rows[0]['when']} ({hits} connections)."
    timeline = "\n".join(
        f"- {r['when']} {r['user']} {r['process']} -> {r['dest']} x{r['count']}" for r in rows
    )
    return {
        "tool": "widen",
        "arg": window,
        "finding": f"{finding}\nTimeline:\n{timeline}",
        "rows": rows,
    }


@app.post("/tools/lens")
def lens(body: dict):
    technique = body["arg"]
    name, confidence, evidence = LENSES[technique]
    finding = f"MITRE mapping: {technique} {name} (confidence {confidence})\n"
    finding += "\n".join(f"- {line}" for line in evidence)
    rows = [
        {"technique": technique, "name": name, "confidence": confidence, "evidence": e}
        for e in evidence
    ]
    return {"tool": "lens", "arg": technique, "finding": finding, "rows": rows}


@app.post("/reset")
def reset():
    attempts.clear()
    return {"ok": True}
