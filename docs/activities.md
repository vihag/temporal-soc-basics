# Activities

Everything that touches the outside world. All of them use `RETRY` (backoff 1s → 10s,
no attempt limit), so an outage becomes a wait.

| Activity | What it does | Timeouts | Idempotent because |
|---|---|---|---|
| `fetch_alert` | GET alert from mock-splunk (first try always fails) | start-to-close 15s | read-only |
| `ai_triage` | mock-llm says low / high | 15s | read-only |
| `ai_investigate` | 15 Splunk searches, 1/s, heartbeat + checkpoint after each | 2 min, heartbeat 5s | read-only; resumes from checkpoint |
| `run_tool` | WIDEN: related events over 24h / 72h / 7d. LENS: MITRE ATT&CK evidence | 15s | read-only |
| `llm_call` | Draft the report (mock-llm takes about 4s; LiteLLM if `LLM_MODEL` is set) | 15s | the result is stored in history, so it's never paid for twice |
| `create_pdf` | reportlab PDF into the shared `reports/` volume | 15s | same file name per draft, overwritten |
| `save_case` | Upsert the case into Postgres | 15s | `ON CONFLICT (workflow_id) DO UPDATE` |
| `submit_to_soar` | File the ticket | 15s | SOAR dedupes on `case-…-soar` |

**Resuming from a heartbeat checkpoint** (`ai_investigate`):

```python
start, hits = activity.info().heartbeat_details or (0, [])
for step in range(start, INVESTIGATE_STEPS):
    activity.heartbeat(step, hits)  # "still alive" + checkpoint
    ...
```

**The SOAR side of idempotency** (`services/mock_soar.py`):

```python
if key in tickets:  # seen this key before: same ticket, nothing new filed
    tickets[key]["requests"] += 1
    return tickets[key]
```
