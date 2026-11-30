"""Mock SOAR: a ticket store that dedupes on the idempotency key (like real SOAR APIs)."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
STORE = Path("/data/tickets.json")  # survives a container restart (volume)
lose_next_reply = False  # chaos switch: file the ticket, then pretend the network dropped


def load() -> dict:
    return json.loads(STORE.read_text()) if STORE.exists() else {}


def save(tickets: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(tickets, indent=2))


@app.post("/tickets")
def create_ticket(body: dict):
    global lose_next_reply
    tickets = load()
    key = body["idempotency_key"]
    if key in tickets:  # seen this key before: same ticket, nothing new filed
        tickets[key]["requests"] += 1
        save(tickets)
        return tickets[key]
    tickets[key] = {"ticket_id": f"SOAR-{len(tickets) + 1:04d}", "requests": 1, **body}
    save(tickets)
    if lose_next_reply:
        lose_next_reply = False
        raise HTTPException(502, "Ticket filed, but the reply was lost")
    return tickets[key]


@app.get("/tickets")
def list_tickets():
    return load()


@app.post("/chaos/lose-next-reply")
def arm_lost_reply():
    global lose_next_reply
    lose_next_reply = True
    return {"ok": True}


@app.post("/reset")
def reset():
    STORE.unlink(missing_ok=True)
    return {"ok": True}
