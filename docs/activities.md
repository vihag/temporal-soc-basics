# Activities and their guarantees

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

!!! note "Declared vs coded"
    Whether to retry is **declared**, not coded. The `RetryPolicy` and the error type an activity
    raises (`non_retryable=True` for bad input or a 4xx answer) tell Temporal what to do; there is
    no retry loop anywhere in our code. The workflow code only decides the **business response**
    once retrying is over for good.

    | Decision | Where it lives | Example |
    |---|---|---|
    | Should this failure be retried? | Declared: `RetryPolicy` + non-retryable error types | Splunk outage: retry. Malformed alert or rejected ticket: don't. |
    | What does a permanent failure mean for the case? | Coded: `except ActivityError` in `workflow.py` | Malformed alert: close the case as `INVALID`. Rejected ticket: undo containment, end as `ROLLED_BACK`. |

    Without the `except`, a permanent failure would fail the whole workflow (shown red in the
    Temporal UI) instead of ending in a clean case outcome that is saved, audited and searchable.

## What each activity guarantees, and what it means for a case

Every activity runs under the same retry policy, but each one protects something different in the
case. The table spells out the story for each: what can go wrong, what Temporal does, and what the
analyst sees as a result.

| Activity | Timeouts and heartbeat | What can go wrong | What Temporal does | What it means for the case |
|---|---|---|---|---|
| `fetch_alert` | 15s start-to-close | Splunk times out (the first fetch of every alert does, on purpose). Or the alert itself is malformed: it has no host. | A timeout is retried after 2s. A malformed alert raises a **non-retryable** `MalformedAlert` error, so it fails once and is not retried. | An outage only delays the case. Bad data ends the case as `INVALID` in about two seconds, instead of being retried forever. |
| `ai_triage` | 15s | The LLM is down or rate-limited. | Retried with backoff until it answers. | The case waits in `NEW` and then carries on. Nothing is lost. |
| `ai_investigate` | 2 min, **heartbeat 5s** | The worker is killed halfway through the 15 searches. | No heartbeat for 5 seconds means the worker is dead, so Temporal retries the activity on another worker. It resumes from the last **checkpoint** (step and clues so far) saved with the heartbeat. | The investigation finishes from where it stopped. Earlier steps (fetch, triage) are not run again, because their results are already in the event history. |
| `run_tool` | 15s | Splunk is down while the analyst widens the search or applies a MITRE lens. | Retried until Splunk is back. | The case stays in `INVESTIGATING`; the analyst's request is not lost, and the next draft includes the result. |
| `llm_call` | 15s | The LLM is down while a draft is being written. | Retried until it answers. The finished draft is stored in the event history. | The case stays in `DRAFTING`, then the draft appears. After a crash the draft is read from history, so you never pay the LLM twice for it. |
| `create_pdf` | 15s | The worker crashes while writing the file. | Retried; the file name is the same for each draft. | One PDF per draft, overwritten, never duplicated. |
| `save_case` | 15s | Postgres is down. | Retried until it is back. The write is an **upsert keyed by workflow id**. | The app database ends up with exactly one row per case, with the latest state. The case cannot finish until its final state is saved. |
| `contain` | 15s | SOAR is down at the moment the analyst approves. | Retried with the **idempotency key** `case-<id>-isolate-host` (or `-disable-user`), so a repeat creates nothing new. | The case waits in `CONTAINING`, then the host is isolated and the user disabled exactly once. |
| `submit_to_soar` | 15s | **Lost reply:** SOAR files the ticket but the reply never arrives. **Rejection:** SOAR refuses the ticket outright. | Lost reply: retried with the same key `case-<id>-soar`, and SOAR returns the ticket it already filed. Rejection (a 4xx answer) is **non-retryable**, so the workflow runs its **compensation**. | Lost reply: one ticket, not two (the records view shows "requests received = 2"). Rejection: both containment steps are undone, newest first, and the case ends as `ROLLED_BACK`, so no host stays isolated without a ticket. |
| `undo_containment` | 15s | SOAR is down during the rollback. | Retried until the undo lands; undoing twice is harmless. | The rollback always completes, even across a worker crash, because the list of steps to undo is part of the workflow's state. |

The review deadline is not an activity. It is a server-side Timer in the workflow, described on the
[workflow page](workflow.md#the-review-deadline-is-a-server-side-timer).

## How would this be done without Temporal

Each guarantee above is one line of configuration or one construct. Without Temporal, each would be
a piece of infrastructure you build, test and operate yourself.

| Guarantee | What you would hand-build | With Temporal |
|---|---|---|
| Durability | A jobs table with status and step columns, checkpoint storage, and crash-recovery code that finds half-done jobs and resumes them | The event history, plus `activity.heartbeat(checkpoint)` |
| Retries | A retry loop with backoff and jitter around every external call, each with its own limits | One `RetryPolicy` |
| Fast failure | A list of "don't retry these" errors in every retry loop | `non_retryable=True` |
| Dead worker detection | Lease or heartbeat columns, plus a reaper process that reclaims stale jobs | `heartbeat_timeout` |
| Human in the loop | A pending-decisions table, an API that writes to it, and a poller or webhook to resume the job | A Signal or an Update, plus `wait_condition` |
| Deadlines | A cron job scanning for overdue cases, and monitoring to make sure the cron runs | A Timer |
| Exactly-once side effects | A dedupe table and careful "did the last call succeed?" logic | Stable idempotency keys derived from the workflow id |
| Compensation | Bookkeeping of what was done, and recovery code that undoes it after a crash | A list of completed steps in workflow state |
| Status search | A separate status table kept in sync with the jobs | Search attributes |

## Code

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
