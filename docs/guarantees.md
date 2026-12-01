# Guarantees

Each guarantee: where it lives in the code, what Temporal does, how to see it, and what you'd
hand-build without Temporal.

| Guarantee | Where | Temporal construct | Show it with |
|---|---|---|---|
| Workflows decide, activities do | `workflow.py` vs `activities.py` | workflow, activity | Benign |
| Durability | `heartbeat_timeout=5s` + checkpoint in `ai_investigate` | heartbeat, event history | Critical run 1, Worker STOP |
| Retries | one `RetryPolicy`: 2s, ×2, max 30s, unlimited | retry policy | any STOP button |
| Fast failure on bad input | `ApplicationError(non_retryable=True)` | non-retryable error | Malformed alert, "reject next ticket" |
| Human in the loop | `user_decision_signal`, `decide` Update, `get_status`, `wait_condition(timeout)` | Signal, Update, Query, Timer | Interactive |
| Deadlines | `wait_condition(..., timeout=30 min)` | server-side Timer | Escalation test |
| Exactly-once effects | keys `case-…-soar`, `case-…-isolate-host`; Postgres upsert | idempotency key | Critical run 2 |
| Undo on permanent failure | reverse loop over completed containment steps | compensation (saga) | Critical run 3 |
| Find cases without a worker | `CaseStatus`, `Severity` upserted by the workflow | search attribute | Temporal UI filter |

!!! tip "Why the server-side timer matters"
    The review deadline is a business SLA. Temporal keeps the timer on the server, so the case
    escalates on time even if every worker has crashed, is mid-deploy, or is scaled to zero.
    A `sleep()` or a cron inside your process dies with that process, and the case silently
    sits unreviewed.

![Escalation guide](img/guide-escalation.png)

## How would this be done without Temporal

| Guarantee | Hand-built | With Temporal |
|---|---|---|
| Durability | A jobs table with status/step columns, checkpoint storage, and crash-recovery code that finds half-done jobs and resumes them | The event history; `activity.heartbeat(checkpoint)` |
| Retries | A retry loop with backoff and jitter around every call, each with its own limits | One `RetryPolicy` |
| Fast failure | A per-call list of "don't retry these" errors | `non_retryable=True` |
| Dead worker detection | Lease/heartbeat columns plus a reaper process | `heartbeat_timeout` |
| Human in the loop | A pending-decisions table, an API that writes to it, a poller or webhook to resume the job | Signal / Update + `wait_condition` |
| Deadlines | A cron scanning for cases past their deadline (and monitoring for the cron) | A Timer |
| Exactly-once | A dedupe table and careful "did the last call succeed?" logic | Stable idempotency keys from the workflow id |
| Compensation | Bookkeeping of what was done, and recovery code that undoes it after a crash | A list of completed steps in workflow state, replayed after any crash |
| Status search | A separate status table kept in sync | Search attributes |

## Why the app has its own Postgres

Temporal's storage (the dev server's built-in store here) holds *execution state*: histories,
timers, task queues. It is not the application's database. The SOC app keeps its own system of
record (cases, dispositions) in Postgres, written by the idempotent `save_case` activity. Keeping
them apart is the normal pattern: app data can be queried, reported on and migrated without
touching Temporal internals.
