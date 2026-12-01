# Scenarios (demo script)

Scenario buttons (bottom left) start a case straight away. The **Guide** link under each button
opens the same script as this page. Every step names the Temporal construct in play and where it
shows in the Temporal UI (open **Event history ↗** from the case card). Retries back off
2s, 4s, 8s, 16s, then every 30s.

![Guide links](img/overview.png)

## Benign: the workflow decides

*Without Temporal:* a jobs table with a status column, a retry loop around every HTTP call, and
crash-recovery code to resume half-done jobs.

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| Case opens | workflow, search attribute | Click **Benign**: a row in NEW | Workflow Execution Started; Upsert Workflow Search Attributes (CaseStatus=NEW) |
| Fetch the alert | activity, retry policy | First fetch fails (503) on purpose; moves on after 2s | `fetch_alert` Activity Task Started **Attempt 2**, Last Failure 503 |
| Triage says low | workflow, activity | TRIAGED, severity low | `ai_triage` Completed; Upsert (Severity=low); no `ai_investigate`, no `llm_call` |
| Save (optional **Postgres STOP** first) | activity, idempotency key | CLOSED; while Postgres is down, In flight shows `save_case` retrying | `save_case` Attempt N, then Workflow Execution Completed |

## Critical: crash, outage, lost reply, rollback

*Without Temporal:* lease columns and a reaper for dead workers, checkpoint storage, a ticket
dedupe table, and compensation bookkeeping to undo containment by hand.

**Run 1: worker crash and SOAR outage**

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| Fetch, triage high | activity, retry policy, search attribute | TRIAGED (high) → INVESTIGATING | Upsert (Severity=high) |
| ~5s into INVESTIGATING: **Worker STOP**, wait 10s, **Worker START** | heartbeat | list shows "no worker" (stage from the `CaseStatus` search attribute); In flight: `ai_investigate` attempt 2, "activity Heartbeat timeout" | `ai_investigate` Activity Task Started **Attempt 2**, Last Failure "Heartbeat timeout"; `fetch_alert`/`ai_triage` not re-run |
| Draft ready | activity, Timer, Query | PENDING_REVIEW, 30:00 countdown | `llm_call` Completed; **Timer Started** (30m); Queries leave no events |
| **SOAR STOP**, **Approve**, **SOAR START** | Signal, retry policy | CONTAINING; In flight `contain` with rising attempt; then FILED | Workflow Execution Signaled; Timer Canceled; `contain` Attempt N; `submit_to_soar` Completed |

![SOAR outage](img/chaos-soar-outage.png)

**Run 2: lost reply (exactly-once)**

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| New Critical case to PENDING_REVIEW, **lose next reply**, **Approve** | idempotency key, retry policy | FILED; **SOAR tickets & DB**: one ticket, requests received = 2 | `submit_to_soar` **Attempt 2**, Last Failure 502, same ticket id |

![Retry in the event history](img/temporal-ui-history.png)

**Run 3: ticket rejected (compensation)**

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| New Critical case to PENDING_REVIEW, **reject next ticket**, **Approve** | non-retryable error, compensation | ROLLED_BACK; audit: Containment ×2 then Compensation ×2 (reverse order); records: both actions "rolled back", no ticket | `submit_to_soar` **Activity Task Failed** after attempt 1 (type Rejected, non-retryable); `undo_containment` ×2 |

![Compensation in the console](img/compensation-console.png)
![Compensation in the Temporal UI](img/temporal-ui-compensation.png)

## Interactive: the analyst steers the AI

*Without Temporal:* a pending-decisions table, a poller or webhook to resume the job, validation in
the API layer, and retry loops around the LLM.

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| During INVESTIGATING press **Approve (Update)** | Update (validator) | "Rejected by validator: Case is INVESTIGATING…" | nothing: refused Updates are not recorded |
| Draft 1: chip **Add containment steps**, **Rewrite** | Signal | draft 2, new lines marked `+` | Signaled (REWRITE); Timer Canceled; `llm_call`; new Timer Started |
| **Splunk STOP**, **Widen 7d**, **Splunk START** | Signal, activity, retry policy | `run_tool` retrying, then events table + timeline in draft 3 | `run_tool` Attempt N, Last Failure; Completed with rows |
| **Lens T1110**, then **LLM STOP** at once, then START | activity, retry policy | stays DRAFTING, `llm_call` retrying; draft 4 gets "MITRE mapping" | `llm_call` Attempt N, Last Failure |
| **Approve (Update)** | Update | "Update result: APPROVE accepted on draft 4. Case is now CONTAINING." → FILED | Workflow Execution **Update Accepted**, Timer Canceled, **Update Completed** (with result) |

![LLM outage](img/chaos-llm-outage.png)
![Update accepted](img/update-accepted.png)

## Escalation test: nobody answers

*Without Temporal:* a cron scanning for overdue cases. If the process holding a `sleep()` dies, the
case silently sits unreviewed.

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| Wait for draft 1 | Timer | PENDING_REVIEW, 45-second countdown | Timer Started (45s) |
| **Worker STOP** during the countdown, START after it ends | Timer, search attribute | ESCALATED, "No analyst decision in time" | **Timer Fired** on time (while the worker was down); Upsert (CaseStatus=ESCALATED) |

!!! tip "Why it matters"
    The deadline is a business SLA. It escalates on time even if workers crash, are mid-deploy or
    scaled to zero. A sleep or cron would die with its process and the case would silently sit unreviewed.

![Countdown](img/escalation-countdown.png)

## Malformed alert: bad input fails fast

*Without Temporal:* every retry loop needs its own "don't retry these" list, or a broken alert is
retried forever.

| Step | Construct | Do / see in the console | Event history |
|---|---|---|---|
| Fetch | non-retryable error vs retry policy | INVALID in ~2s: "Malformed alert …: no host field" | `fetch_alert` **Activity Task Failed**, attempt 2 (attempt 1 was the usual 503, retried), type MalformedAlert |
| Close | workflow, search attribute | DB row with INVALID | Upsert (CaseStatus=INVALID); Workflow Execution Completed |

![Non-retryable failure](img/temporal-ui-nonretryable.png)

## Find cases in the Temporal UI

`CaseStatus IN ("ROLLED_BACK","INVALID","ESCALATED")` or `Severity="high" AND ExecutionStatus="Running"`.
See [search attributes](messages.md#search-attributes).

## Reset

**Reset everything** restarts stopped containers, terminates running cases, clears SOAR tickets,
containment, Postgres and PDFs, and clears the case panel.
