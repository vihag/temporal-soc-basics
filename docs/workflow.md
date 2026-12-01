# The workflow

`CaseWorkflow` in `workflow.py` has the shape of the `GenerateReportWorkflow` in Temporal's
durable-AI tutorial: call activities, then loop on a human decision. Workflow id = `case-<alert id>`,
so one alert can never open two cases.

```mermaid
stateDiagram-v2
  [*] --> NEW
  NEW --> INVALID: malformed alert (non-retryable)
  NEW --> TRIAGED: fetch_alert, ai_triage
  TRIAGED --> CLOSED: severity low
  TRIAGED --> INVESTIGATING: severity high
  INVESTIGATING --> DRAFTING: ai_investigate
  DRAFTING --> PENDING_REVIEW: llm_call, create_pdf, save_case
  PENDING_REVIEW --> DRAFTING: rewrite
  PENDING_REVIEW --> INVESTIGATING: widen / lens (run_tool)
  PENDING_REVIEW --> REJECTED: reject
  PENDING_REVIEW --> ESCALATED: timer fired, or 4 drafts
  PENDING_REVIEW --> Saga: approve
  state "Saga (compensation)" as Saga {
    state "isolate host (CONTAINING)" as isolate
    state "disable user (CONTAINING)" as disable
    state "file ticket, submit_to_soar (FILING)" as file
    state "undo disable user (ROLLING_BACK)" as undo_disable
    state "undo isolate host (ROLLING_BACK)" as undo_isolate
    [*] --> isolate
    isolate --> disable
    disable --> file
    file --> undo_disable: ticket rejected
    undo_disable --> undo_isolate: newest first
  }
  Saga --> FILED: ticket filed
  Saga --> ROLLED_BACK: containment undone
```

*The boxed section is the saga: each containment step that succeeds registers an undo, and if
the ticket is rejected the undos run newest-first before the case ends `ROLLED_BACK`.*

### Finishing stages

When the workflow decides an outcome, it does not show the final stage straight away. It first
shows a finishing stage and saves the final record with `save_case`. Only after that save succeeds
does it show the final stage and complete. So with Postgres down, a benign case shows `CLOSING`
until Postgres is back, and only then `CLOSED`.

| Outcome decided | Shown while saving | Shown when saved |
|---|---|---|
| Low severity | `CLOSING` | `CLOSED` |
| Ticket filed | `FILING` | `FILED` |
| Analyst rejected | `REJECTING` | `REJECTED` |
| Nobody decided in time | `ESCALATING` | `ESCALATED` |
| Ticket refused and containment undone | `ROLLING_BACK` | `ROLLED_BACK` |
| Malformed alert | `INVALIDATING` | `INVALID` |

The state diagram above shows the final stages only. Every stage is also written to the
`CaseStatus` search attribute.

Every stage change is also written to the `CaseStatus` search attribute, so you can filter in
the Temporal UI (see [messages](messages.md#search-attributes)).

## Step by step

**1. Gather facts.** One retry policy for everything. A malformed alert is non-retryable.

```python
RETRY = RetryPolicy(
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
    maximum_interval=timedelta(seconds=30),
)  # no maximum_attempts: an outage becomes a wait

try:
    alert = await workflow.execute_activity(fetch_alert, input.alert_id, **QUICK)
except ActivityError as err:  # only non-retryable errors get here
    return await self._finish("INVALID", str(err.cause))
```

**2. Decide.** Plain Python, so it's replayed the same way after any crash.

```python
if triage.severity == "low":
    return await self._finish("CLOSED", triage.summary)
```

**3. Investigate slowly, with heartbeats.**

```python
self.case.findings = await workflow.execute_activity(
    ai_investigate,
    alert,
    start_to_close_timeout=timedelta(minutes=2),
    heartbeat_timeout=timedelta(seconds=5),  # no heartbeat for 5s = worker is dead, retry
    retry_policy=RETRY,
)
```

**4. Draft → PDF → save → wait for the analyst.** The tutorial's loop, with a deadline.

```python
while continue_user_input_loop:
    self.case.report = await workflow.execute_activity(llm_call, LLMCallInput(prompt), **QUICK)
    self.case.pdf = await workflow.execute_activity(create_pdf, PDFGenerationInput(...), **QUICK)
    await workflow.execute_activity(save_case, self.case, **QUICK)
    try:
        await workflow.wait_condition(
            lambda: self._user_decision.decision != UserDecision.WAIT, timeout=timeout
        )
    except TimeoutError:  # server-side timer fired
        return await self._finish("ESCALATED", "No analyst decision in time")
    # APPROVE ends the loop; REWRITE adds feedback; WIDEN / LENS run a tool and redraft
```

### The review deadline is a server-side Timer

The `timeout` on `wait_condition` is a Temporal **Timer**. It is kept by the Temporal server, not by
the worker: you can see Timer Started, then Timer Canceled (a decision arrived) or Timer Fired (nobody
decided) in the event history.

!!! tip "Why it matters"
    The review deadline is a business SLA. Because the Timer lives on the server, the case escalates
    on time even if every worker has crashed, is in the middle of a deploy, or has been scaled to
    zero. A `sleep()` or a cron job inside your own process would die with that process, and the
    case would silently sit unreviewed.

![Escalation guide](img/guide-escalation.png)

**5. Contain, then file exactly one ticket — a saga.** If filing fails for good, undo the
containment steps that succeeded, newest first.

```python
undo = []
try:
    for action, target in [("isolate host", alert.host), ("disable user", alert.user)]:
        step = Containment(f"{wf_id}-{action.replace(' ', '-')}", action, target)
        await workflow.execute_activity(contain, step, **QUICK)
        undo.append(step)
    self.case.ticket_id = await workflow.execute_activity(
        submit_to_soar, args=[f"{wf_id}-soar", ...], **QUICK
    )
except ActivityError as err:  # non-retryable: SOAR refused the ticket
    for step in reversed(undo):
        await workflow.execute_activity(undo_containment, step, **QUICK)
    return await self._finish("ROLLED_BACK", f"Filing failed: {err.cause}")
```

The `undo` list is workflow state, so it survives a worker crash: the compensation still runs.

!!! note "Replay-safe audit trail"
    Audit entries use `workflow.now()`, not `datetime.now()`, so replaying the history gives
    the same timestamps.
