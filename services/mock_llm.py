"""Mock LLM provider: deterministic triage and report drafts. Free and predictable."""

from fastapi import FastAPI

app = FastAPI()


@app.post("/triage")
def triage(alert: dict):
    if alert["rule"].startswith("benign"):
        return {"severity": "low", "summary": f"{alert['rule']} on {alert['host']}: known admin."}
    return {"severity": "high", "summary": f"{alert['rule']} on {alert['host']}: likely intrusion."}


@app.post("/draft")
def draft(body: dict):
    """Turn the prompt's facts (and any analyst feedback) into a report."""
    facts, *feedback = body["prompt"].split("Additional instructions:")
    text = "Incident report\n\n" + facts.split("FACTS:")[-1].strip()
    text += "\n\nRecommended action: isolate the host and block the C2 IP."
    if feedback:
        text += "\n\nAnalyst feedback addressed: " + "; ".join(f.strip() for f in feedback)
    return {"text": text}
