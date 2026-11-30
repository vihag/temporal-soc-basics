# Signals, queries, timers

| Kind | Name | Used for | In the event history |
|---|---|---|---|
| Signal | `user_decision_signal(UserDecisionSignal)` | approve, reject, rewrite, widen, lens | `WorkflowExecutionSignaled` |
| Query | `get_status() -> CaseStatus` | console polling: stage, drafts, audit, deadline | nothing (queries are read-only) |
| Timer | `wait_condition(..., timeout=30 min)` (45s in Escalation test) | review deadline | `TimerStarted`, then `TimerCanceled` (a decision came) or `TimerFired` (escalate) |

```python
@workflow.signal
async def user_decision_signal(self, decision_data: UserDecisionSignal) -> None:
    self._user_decision = decision_data  # just store it; the run loop acts on it


@workflow.query
def get_status(self) -> CaseStatus:
    return self.case
```

The Signal carries `decision`, `additional_prompt` (feedback, window, MITRE id or reason) and
`analyst` (for the audit trail).

**Why a Signal and not an Update?** We match the tutorial. A Signal is fire-and-forget: the
sender gets no answer. An **Update** returns a result and can have a validator that refuses
bad input (for example "approve" before a draft exists) before it ever reaches history.
That's the natural next step.

**Timers live on the server.** In the Escalation test, stop the worker during the countdown:
`TimerFired` still happens on time, and the case completes as ESCALATED once a worker is back.
