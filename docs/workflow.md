# The workflow

`CaseWorkflow` in `workflow.py` follows the shape of Temporal's durable-AI tutorial
(`GenerateReportWorkflow`): call activities, then loop on a human Signal. Workflow id = `case-<alert id>`.

```mermaid
stateDiagram-v2
  [*] --> NEW
  NEW --> TRIAGED: fetch_alert, ai_triage
  TRIAGED --> CLOSED: severity low
  TRIAGED --> INVESTIGATING: severity high
  INVESTIGATING --> DRAFTING: ai_investigate
  DRAFTING --> PENDING_REVIEW: llm_call, create_pdf, save_case
  PENDING_REVIEW --> DRAFTING: rewrite
  PENDING_REVIEW --> INVESTIGATING: widen / lens (run_tool)
  PENDING_REVIEW --> FILING: approve
  PENDING_REVIEW --> REJECTED: reject
  PENDING_REVIEW --> ESCALATED: timer fired, or 4 drafts
  FILING --> FILED: submit_to_soar
  CLOSED --> [*]
  FILED --> [*]
  REJECTED --> [*]
  ESCALATED --> [*]
```

## Step by step

**1. Gather facts.** Activities with one shared retry policy.

```python
RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(seconds=10))
alert = await workflow.execute_activity(fetch_alert, input.alert_id, **QUICK)
triage = await workflow.execute_activity(ai_triage, alert, **QUICK)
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
    heartbeat_timeout=timedelta(seconds=5),  # no heartbeat for 5s = worker is dead, retry elsewhere
    retry_policy=RETRY,
)
```

**4. Draft → PDF → save → wait for the analyst.** The tutorial's loop, with a timeout.

```python
while continue_user_input_loop:
    self.case.report = await workflow.execute_activity(
        llm_call, LLMCallInput(prompt=prompt), **QUICK
    )
    self.case.pdf = await workflow.execute_activity(create_pdf, PDFGenerationInput(...), **QUICK)
    await workflow.execute_activity(save_case, self.case, **QUICK)
    try:
        await workflow.wait_condition(
            lambda: self._user_decision.decision != UserDecision.WAIT, timeout=timeout
        )
    except TimeoutError:
        return await self._finish("ESCALATED", "No analyst decision in time")
    # APPROVE ends the loop; REWRITE adds feedback; WIDEN / LENS run a tool and add its finding
```

**5. File exactly one ticket.**

```python
key = f"{workflow.info().workflow_id}-soar"  # same on every retry and every replay
self.case.ticket_id = await workflow.execute_activity(submit_to_soar, args=[key, ...], **QUICK)
```

!!! note "Replay-safe audit trail"
    Audit entries use `workflow.now()`, not `datetime.now()`, so replaying the history gives
    the same timestamps.
