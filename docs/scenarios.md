# Scenarios (demo script)

This page is the full demo script. The console shows the same text when you click **Guide ›** on a scenario card.

How to use it:

- Clicking a scenario card starts a case straight away.
- To see the Temporal side, open the case and click **Event history ↗**.
- In the Temporal UI, open the **Event History** tab. The event names below are the ones it shows.
- Failed calls are retried after 2, 4, 8 and 16 seconds. After that they are retried every 30 seconds.

![Console with the scenario cards](img/overview.png)

![Guide for the Critical scenario](img/guide-critical.png)

## Benign: a false positive closes itself

The workflow decides on its own. No analyst and no LLM draft are needed.

Without Temporal you would build:

- A jobs table with a status column.
- A retry loop around every call to another service.
- Code that finds half-done jobs after a crash and resumes them.

Steps:

1. **Start the case.**
    - Click
        - Click the Benign card.
    - You'll see (console)
        - A new case appears in the list.
        - Its stage is NEW.
    - In Temporal UI look for
        - Workflow Execution Started.
        - Upsert Workflow Search Attributes. CaseStatus is set to NEW.
    - Temporal construct: Workflow and search attribute
2. **Watch the first Splunk fetch fail and retry.**
    - Click
        - Nothing. Just watch.
    - You'll see (console)
        - The stage stays at NEW for about 2 seconds.
        - Then the case moves on by itself.
    - In Temporal UI look for
        - Activity Task Started for fetch_alert shows Attempt 2.
        - Its Last Failure field shows the 503 error from Splunk.
    - Temporal construct: Activity and retry policy
3. **Watch triage close the case.**
    - Click
        - Nothing. Just watch.
    - You'll see (console)
        - The stage changes to TRIAGED.
        - Severity is low.
        - The stage then changes to CLOSED.
    - In Temporal UI look for
        - Activity Task Completed for ai_triage. The result says severity low.
        - There are no events for ai_investigate or llm_call. They never ran.
        - Workflow Execution Completed.
    - Temporal construct: Workflow (the decision is plain code)
4. **Optional: run it again with Postgres down.**
    - Click
        - Click Postgres STOP.
        - Click the Benign card.
        - Wait about 10 seconds.
        - Click Postgres START.
    - You'll see (console)
        - The stage says CLOSED straight away.
        - The In flight line shows save_case retrying.
        - After START the In flight line disappears.
        - Click SOAR tickets & DB. The case has one row in the database.
    - In Temporal UI look for
        - Activity Task Started for save_case shows an Attempt above 1.
        - Workflow Execution Completed comes only after that.
    - Temporal construct: Retry policy and an idempotent upsert

## Critical: crash, outage, lost reply and rollback

Three runs of the same case type. Each one breaks something different.

Without Temporal you would build:

- Lease columns and a reaper process to find jobs whose worker died.
- Storage for checkpoints.
- A table to stop duplicate tickets.
- Bookkeeping to undo containment by hand when filing fails.

### Run 1: the worker crashes, then SOAR goes down

Steps:

1. **Start the case.**
    - Click
        - Click the Critical card.
    - You'll see (console)
        - The stage goes from NEW to TRIAGED.
        - Severity is high.
        - The stage then changes to INVESTIGATING.
    - In Temporal UI look for
        - Upsert Workflow Search Attributes. Severity is set to high.
    - Temporal construct: Workflow and search attribute
2. **Stop the worker during the investigation.**
    - Click
        - Wait until the stage has shown INVESTIGATING for about 5 seconds.
        - Click Worker STOP.
    - You'll see (console)
        - The case list shows "no worker" next to the stage.
        - The stage still shows. It comes from the CaseStatus search attribute on the server.
        - The In flight line still shows ai_investigate. That also comes from the server.
    - In Temporal UI look for
        - Nothing new yet. Temporal is waiting for the heartbeat timeout.
    - Temporal construct: Heartbeat
3. **Start the worker again.**
    - Click
        - Wait about 10 seconds.
        - Click Worker START.
    - You'll see (console)
        - The In flight line shows ai_investigate at attempt 2.
        - The last error says "activity Heartbeat timeout".
        - The investigation finishes faster this time. It resumes from its last checkpoint.
    - In Temporal UI look for
        - Activity Task Started for ai_investigate shows Attempt 2.
        - Its Last Failure says the heartbeat timed out.
        - fetch_alert and ai_triage each completed only once. They were not run again.
    - Temporal construct: Heartbeat and event history
4. **Wait for the draft report.**
    - Click
        - Nothing. Wait about 10 seconds.
    - You'll see (console)
        - The stage changes to DRAFTING.
        - Then it changes to PENDING_REVIEW.
        - Draft 1 and a PDF link appear.
        - A 30-minute countdown starts.
    - In Temporal UI look for
        - Activity Task Completed for llm_call. The draft text is stored in this event.
        - Timer Started with a 30-minute duration.
    - Temporal construct: Activity, Timer and Query
5. **Take SOAR down and approve.**
    - Click
        - Click SOAR STOP.
        - Click Approve.
    - You'll see (console)
        - The stage changes to CONTAINING.
        - The In flight line shows contain.
        - Its attempt number keeps rising.
        - The last error is a connection error.
    - In Temporal UI look for
        - Workflow Execution Signaled.
        - Timer Canceled. The review deadline is no longer needed.
    - Temporal construct: Signal and retry policy
6. **Bring SOAR back.**
    - Click
        - Click SOAR START.
    - You'll see (console)
        - Within about 30 seconds the stage changes to FILED.
        - Click SOAR tickets & DB.
        - There is one ticket for this case. Its "requests received" is 1.
        - Two containment actions are listed as active.
    - In Temporal UI look for
        - Activity Task Started for contain shows an Attempt above 1.
        - Activity Task Completed for submit_to_soar. The result is the ticket id.
    - Temporal construct: Retry policy

![SOAR outage in the console](img/chaos-soar-outage.png)

### Run 2: SOAR loses its reply

Steps:

1. **Start a new Critical case.**
    - Click
        - Click the Critical card.
        - Wait for the stage to reach PENDING_REVIEW.
    - You'll see (console)
        - Draft 1 and the countdown appear.
    - In Temporal UI look for
        - Timer Started.
    - Temporal construct: Workflow
2. **Make SOAR lose its next reply.**
    - Click
        - Click "lose next reply" under SOAR glitch.
    - You'll see (console)
        - Nothing changes yet. The glitch waits for the next ticket.
    - In Temporal UI look for
        - Nothing yet.
    - Temporal construct: None. This is a chaos switch.
3. **Approve.**
    - Click
        - Click Approve.
    - You'll see (console)
        - The stage changes to FILED after about 2 seconds.
        - Click SOAR tickets & DB.
        - This case has one ticket.
        - Its "requests received" is 2. The second request reused the same key.
    - In Temporal UI look for
        - Activity Task Started for submit_to_soar shows Attempt 2.
        - Its Last Failure is a 502 error.
        - Activity Task Completed returns the same ticket id.
    - Temporal construct: Idempotency key

![Retry in the event history](img/temporal-ui-history.png)

### Run 3: SOAR rejects the ticket

Steps:

1. **Start a new Critical case.**
    - Click
        - Click the Critical card.
        - Wait for the stage to reach PENDING_REVIEW.
    - You'll see (console)
        - Draft 1 and the countdown appear.
    - In Temporal UI look for
        - Timer Started.
    - Temporal construct: Workflow
2. **Make SOAR reject the next ticket.**
    - Click
        - Click "reject next ticket" under SOAR glitch.
    - You'll see (console)
        - Nothing changes yet.
    - In Temporal UI look for
        - Nothing yet.
    - Temporal construct: None. This is a chaos switch.
3. **Approve.**
    - Click
        - Click Approve.
    - You'll see (console)
        - Within a second the stage changes to ROLLED_BACK.
        - The audit trail shows two Containment lines.
        - After them it shows two Compensation lines in reverse order.
        - Click SOAR tickets & DB. Both containment actions say "rolled back".
        - There is no ticket for this case.
    - In Temporal UI look for
        - Activity Task Failed for submit_to_soar after one attempt.
        - The failure is marked non-retryable.
        - Two undo_containment activities follow.
        - The first one undoes "disable user". The second one undoes "isolate host".
    - Temporal construct: Non-retryable error and compensation

![Compensation in the console](img/compensation-console.png)

![Compensation in the Temporal UI](img/temporal-ui-compensation.png)

## Interactive: the analyst steers the AI

You review each draft and ask for changes. Two services fail along the way.

Without Temporal you would build:

- A table of pending decisions.
- A poller or webhook that resumes the job when someone clicks.
- Request checks in the API layer.
- A retry loop around the LLM call.

Steps:

1. **Start the case.**
    - Click
        - Click the Interactive card.
    - You'll see (console)
        - The stage goes from NEW to TRIAGED.
        - Then it changes to INVESTIGATING.
    - In Temporal UI look for
        - Workflow Execution Started.
    - Temporal construct: Workflow
2. **Try to approve too early with an Update.**
    - Click
        - While the stage is INVESTIGATING, click Approve (Update).
    - You'll see (console)
        - A red line appears right away.
        - It says "Rejected by validator: Case is INVESTIGATING".
        - The other decision buttons stay disabled.
    - In Temporal UI look for
        - Nothing. A rejected Update is never written to the history.
    - Temporal construct: Update with a validator
3. **Wait for draft 1.**
    - Click
        - Nothing. Wait about 20 seconds.
    - You'll see (console)
        - The stage changes to PENDING_REVIEW.
        - Draft 1 and a 30-minute countdown appear.
    - In Temporal UI look for
        - Timer Started.
    - Temporal construct: Timer
4. **Ask for a rewrite.**
    - Click
        - Click the chip "Add containment steps".
        - Click Rewrite.
    - You'll see (console)
        - The stage changes to DRAFTING.
        - Draft 2 appears after about 4 seconds.
        - New lines are marked with a plus sign.
    - In Temporal UI look for
        - Workflow Execution Signaled.
        - Timer Canceled.
        - A new llm_call.
        - A new Timer Started.
    - Temporal construct: Signal
5. **Widen the search while Splunk is down.**
    - Click
        - Click Splunk STOP.
        - Choose 7d in the window list.
        - Click Widen search.
        - Wait about 10 seconds.
        - Click Splunk START.
    - You'll see (console)
        - The In flight line shows run_tool.
        - Its attempt number keeps rising until START.
        - An events table then appears under Tool results.
        - Draft 3 adds a timeline. Its lines are marked with plus signs.
    - In Temporal UI look for
        - Activity Task Started for run_tool shows an Attempt above 1.
        - Activity Task Completed holds the event rows.
    - Temporal construct: Activity and retry policy
6. **Apply a MITRE lens while the LLM is down.**
    - Click
        - Choose T1110 Brute Force.
        - Click Apply MITRE lens.
        - Right away, click LLM STOP.
        - Wait about 10 seconds.
        - Click LLM START.
    - You'll see (console)
        - The stage stays at DRAFTING.
        - The In flight line shows llm_call retrying.
        - After START, draft 4 appears.
        - It adds a section called MITRE mapping.
    - In Temporal UI look for
        - Activity Task Started for llm_call shows an Attempt above 1.
    - Temporal construct: Retry policy
7. **Approve with an Update.**
    - Click
        - Click Approve (Update).
    - You'll see (console)
        - A green line shows the answer from the workflow.
        - It says "APPROVE accepted on draft 4. Case is now CONTAINING."
        - The stage then changes to FILED.
    - In Temporal UI look for
        - Workflow Execution Update Accepted.
        - Timer Canceled.
        - Workflow Execution Update Completed. It holds the result text.
    - Temporal construct: Update

![Update rejected](img/update-rejected.png)

![LLM outage](img/chaos-llm-outage.png)

![Update accepted](img/update-accepted.png)

## Escalation test: nobody answers

The review timeout is 45 seconds. Nobody decides, so the case escalates.

Without Temporal you would build:

- A cron job that scans for cases past their deadline.
- If the process that holds a sleep() dies, the case silently sits unreviewed.

Steps:

1. **Start the case.**
    - Click
        - Click the Escalation test card.
    - You'll see (console)
        - The case runs like a Critical case.
    - In Temporal UI look for
        - Workflow Execution Started.
    - Temporal construct: Workflow
2. **Wait for draft 1.**
    - Click
        - Nothing. Wait about 20 seconds.
    - You'll see (console)
        - The stage changes to PENDING_REVIEW.
        - A 45-second countdown starts.
    - In Temporal UI look for
        - Timer Started with a 45-second duration.
    - Temporal construct: Timer
3. **Stop the worker during the countdown.**
    - Click
        - Click Worker STOP.
    - You'll see (console)
        - The case list shows "no worker".
        - The countdown keeps running.
    - In Temporal UI look for
        - Nothing new yet.
    - Temporal construct: Timer on the server
4. **Start the worker after the countdown ends.**
    - Click
        - Wait until the countdown reaches 0:00.
        - Click Worker START.
    - You'll see (console)
        - The stage changes to ESCALATED.
        - The note says "No analyst decision in time".
    - In Temporal UI look for
        - Timer Fired at the deadline. It fired while the worker was down.
        - Upsert Workflow Search Attributes. CaseStatus is set to ESCALATED.
    - Temporal construct: Timer and search attribute
    - Why it matters
        - The deadline is a business SLA.
        - The timer lives on the Temporal server, so the case escalates on time even if workers crash, are mid-deploy or are scaled to zero.
        - A sleep() or a cron in your own process would die with it, and the case would silently sit unreviewed.

![Countdown](img/escalation-countdown.png)

## Malformed alert: bad input fails fast

The alert has no host. Retrying cannot fix that, so the case stops at once.

Without Temporal you would build:

- Every retry loop needs its own list of errors not to retry.
- Without that list, a broken alert is retried forever.

Steps:

1. **Start the case.**
    - Click
        - Click the Malformed alert card.
    - You'll see (console)
        - Within about 2 seconds the stage changes to INVALID.
        - The note says "Malformed alert … no host field".
    - In Temporal UI look for
        - Activity Task Failed for fetch_alert.
        - It failed on attempt 2. Attempt 1 was the usual Splunk 503, and that one was retried.
        - The failure type is MalformedAlert. It is marked non-retryable.
        - Workflow Execution Completed. The workflow itself did not fail.
    - Temporal construct: Non-retryable error
2. **Compare it with an outage.**
    - Click
        - Nothing. Open the history of any case from an outage run above.
    - You'll see (console)
        - Nothing new in the console.
    - In Temporal UI look for
        - In an outage the attempt number keeps growing.
        - There is no Activity Task Failed event.
    - Temporal construct: Retry policy

![Non-retryable failure](img/temporal-ui-nonretryable.png)

## Find cases in the Temporal UI

Paste one of these filters into the search box on the Workflows page:

- `CaseStatus IN ("ROLLED_BACK","INVALID","ESCALATED")`
- `Severity="high" AND ExecutionStatus="Running"`

See [search attributes](messages.md#search-attributes) for more.

## Reset

**Reset everything** puts the demo back to a clean start.

- It restarts any stopped containers.
- It ends all running cases.
- It clears SOAR tickets and containment actions.
- It clears the Postgres table and the PDFs.
- It clears the case panel.
