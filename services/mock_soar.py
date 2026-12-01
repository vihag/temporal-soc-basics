"""Mock SOAR: a ticket store that dedupes on the idempotency key (like real SOAR APIs)."""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException

app = FastAPI()
STORE = Path("/data/tickets.json")  # survives a container restart (volume)
lose_next_reply = False  # chaos switch: file the ticket, then pretend the network dropped
reject_next = False  # chaos switch: refuse the next ticket for good (422 -> non-retryable)


def load(name: str = "tickets") -> dict:
    path = STORE.with_name(f"{name}.json")
    return json.loads(path.read_text()) if path.exists() else {}


def save(data: dict, name: str = "tickets") -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.with_name(f"{name}.json").write_text(json.dumps(data, indent=2))


@app.post("/tickets")
def create_ticket(body: dict):
    global lose_next_reply, reject_next
    if reject_next:
        reject_next = False
        raise HTTPException(422, "Ticket rejected: SOAR playbook refused this case")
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


@app.post("/chaos/reject-next")
def arm_reject():
    global reject_next
    reject_next = True
    return {"ok": True}


@app.post("/containment")
def contain(body: dict):
    actions = load("containment")
    actions.setdefault(body["key"], {**body, "state": "active"})  # same key: nothing new
    save(actions, "containment")
    return actions[body["key"]]


@app.post("/containment/{key}/undo")
def undo(key: str):
    actions = load("containment")
    if key in actions:
        actions[key]["state"] = "rolled back"
        save(actions, "containment")
    return {"ok": True}


@app.get("/containment")
def list_containment():
    return load("containment")


@app.post("/reset")
def reset():
    global lose_next_reply, reject_next
    lose_next_reply = reject_next = False
    STORE.unlink(missing_ok=True)
    STORE.with_name("containment.json").unlink(missing_ok=True)
    return {"ok": True}
