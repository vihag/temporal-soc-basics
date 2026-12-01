# Activities

Everything that touches the outside world. The workflow passes every activity the same
`RETRY` policy: **2s, 4s, 8s, 16s, then every 30s, no attempt limit**, so an outage becomes a wait.
`call()` in `activities.py` turns any **4xx** answer into a non-retryable `ApplicationError`
(the request is wrong; retrying can't fix it), and lets connection errors and 5xx retry.

## What each one does

| Activity | What it does |
|---|---|
| `fetch_alert` | Reads the alert (rule, host, user) from mock-splunk. The first fetch of every alert fails with 503 on purpose, to show a retry. Validates the alert: no host → `MalformedAlert`. |
| `ai_triage` | Asks the (mock) LLM for a severity and a one-line summary. `low` closes the case; `high` goes on. |
| `ai_investigate` | The slow "agentic" step: 15 Splunk searches, one per second, collecting clues (encoded PowerShell from a macro, a C2 IP). Heartbeats after each search with a checkpoint (step, hits so far). |
| `run_tool` | Analyst tools. **Widen**: related events on the host over 24h / 72h / 7d, returned as rows, a summary and a timeline. **Lens**: evidence for a MITRE ATT&CK technique with a confidence level. The finding is added to the next draft. |
| `llm_call` | Drafts the incident report from the facts and the analyst's instructions (mock takes ~4s; real LLM via LiteLLM if `LLM_MODEL` is set). Same shape as the tutorial's `llm_call`. |
| `create_pdf` | Renders the draft to a PDF with reportlab, into the shared `reports/` volume. Same as the tutorial's `create_pdf`. |
| `save_case` | Upserts the whole case into the app's Postgres (`cases` table, keyed by workflow id). Runs when a draft is ready and at the end. |
| `contain` | Records a containment action in SOAR: isolate the host, disable the user. |
| `undo_containment` | Compensation for `contain`: release the host / re-enable the user. |
| `submit_to_soar` | Files the incident ticket with the final report and PDF. |

## Guarantees per activity

| Activity | Timeouts | Heartbeat | Idempotency | Dependency down | Non-retryable / compensation |
|---|---|---|---|---|---|
| `fetch_alert` | start-to-close 15s | – | read-only | Splunk: retries until back | `MalformedAlert` → case `INVALID` at once |
| `ai_triage` | 15s | – | read-only | LLM: retries | – |
| `ai_investigate` | 2 min | 5s, with checkpoint | read-only; resumes from checkpoint | Splunk: retries; dead worker detected in 5s and resumed elsewhere | – |
| `run_tool` | 15s | – | read-only | Splunk: retries, stage stays `INVESTIGATING` | – |
| `llm_call` | 15s | – | result stored in history: never paid for twice | LLM: retries, stage stays `DRAFTING` | – |
| `create_pdf` | 15s | – | same file name per draft, overwritten | – (local) | – |
| `save_case` | 15s | – | `ON CONFLICT (workflow_id) DO UPDATE` | Postgres: retries; workflow can't complete until saved | – |
| `contain` | 15s | – | key `case-…-isolate-host`: same key, nothing new | SOAR: retries, stage stays `CONTAINING` | undone by `undo_containment` if filing fails |
| `undo_containment` | 15s | – | sets state "rolled back"; repeatable | SOAR: retries until the undo lands | – |
| `submit_to_soar` | 15s | – | key `case-…-soar`: SOAR returns the same ticket | SOAR: retries, stage stays `FILING` | 4xx (rejected) → non-retryable → compensation, `ROLLED_BACK` |

**Resuming from a heartbeat checkpoint** (`ai_investigate`):

```python
start, hits = activity.info().heartbeat_details or (0, [])
for step in range(start, INVESTIGATE_STEPS):
    activity.heartbeat(step, hits)  # "still alive" + checkpoint
    ...
```

**Bad input fails fast** (`fetch_alert`):

```python
if not data.get("host"):  # no retry will ever fix this
    raise ApplicationError(
        f"Malformed alert {alert_id}: no host field", type="MalformedAlert", non_retryable=True
    )
```

**The SOAR side of idempotency** (`services/mock_soar.py`):

```python
if key in tickets:  # seen this key before: same ticket, nothing new filed
    tickets[key]["requests"] += 1
    return tickets[key]
```
