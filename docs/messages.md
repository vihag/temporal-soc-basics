# Signals, Updates, Queries, Timers

| Kind | Name | Used for | In the event history |
|---|---|---|---|
| Signal | `user_decision_signal(UserDecisionSignal)` | the console's Reject, Rewrite, Widen and Lens buttons | Workflow Execution Signaled |
| Update | `decide(UserDecisionSignal) -> str`, with a validator | the console's Approve button | Workflow Execution Update Accepted and Update Completed. A refused Update leaves nothing. |
| Query | `get_status() -> CaseStatus` | console polling: stage, drafts, audit, deadline | nothing (read-only) |
| Timer | `wait_condition(..., timeout=30 min)` (45s in the Escalation test) | review deadline | Timer Started, then Timer Canceled (a decision came) or Timer Fired (escalate) |
| Search attributes | `CaseStatus`, `Severity` (Keyword) | filter cases in the Temporal UI; list status when no worker is up | Upsert Workflow Search Attributes |

The decision carries `decision`, `additional_prompt` (feedback, window, MITRE id or reason) and
`analyst` (for the audit trail).

## Signal and Update

The analyst's decision reaches the waiting workflow in one of two ways, depending on what the
analyst needs back. The human-in-the-loop pattern itself comes from Temporal's durable-AI tutorial:
[module_one_03_human_in_the_loop](https://github.com/temporalio/edu-ai-workshop-foundations/tree/main/demos/module_one_03_human_in_the_loop)
([walkthrough](https://learn.temporal.io/tutorials/ai/building-durable-ai-applications/human-in-the-loop/)).

**Steering actions are Signals.** Reject, Rewrite, Widen and Lens are fire-and-forget. The
handler only stores the decision. The run loop wakes up from its `wait_condition` and acts on it,
and the console sees the outcome through the `get_status` Query it already polls. The analyst
doesn't need an answer here: the next draft, or the closed case, is the answer.
These buttons are only enabled while a draft is waiting for review.

```python
@workflow.signal
async def user_decision_signal(self, decision_data: UserDecisionSignal) -> None:
    self._user_decision = decision_data  # just store it; the run loop acts on it
```

**Approve is an Update.** Approving starts containment and files a ticket, so the analyst needs
an immediate, validated answer: did my approval land, and on which draft? The caller waits for the
workflow's reply, and a validator can refuse the request *before* it is accepted. A refused Update
is never written to the event history. The console's **Approve** button is deliberately always
enabled: press it while the case is still `INVESTIGATING` and you get "Rejected by validator: Case
is INVESTIGATING…" straight back. On a draft waiting for review you get "APPROVE accepted on draft N.
Case is now CONTAINING."

```python
@workflow.update
async def decide(self, decision_data: UserDecisionSignal) -> str:
    self._user_decision = decision_data
    draft = self.case.drafts
    await workflow.wait_condition(lambda: self.case.status != "PENDING_REVIEW")
    return f"{decision_data.decision} accepted on draft {draft}. Case is now {self.case.status}."


@decide.validator
def validate_decide(self, decision_data: UserDecisionSignal) -> None:
    if self.case.status != "PENDING_REVIEW" or self._user_decision.decision != UserDecision.WAIT:
        raise ValueError(f"Case is {self.case.status}: there is no draft waiting for review")
    if decision_data.decision != UserDecision.APPROVE and not decision_data.additional_prompt:
        raise ValueError(f"{decision_data.decision} needs text (feedback, window, technique)")
    if decision_data.decision in TRY_AGAIN and self.case.drafts >= MAX_DRAFTS:
        raise ValueError(f"Draft limit ({MAX_DRAFTS}) reached: approve or reject")
```

| | Signal | Update |
|---|---|---|
| The caller gets | nothing (fire-and-forget) | a result, or the validator's error |
| Bad input | recorded in history; the workflow has to cope with it | refused before it reaches history |
| Needs a worker to be running | no: it is delivered when a worker returns | yes: the validator runs in the worker |
| Use it when | the sender doesn't need to wait: alerts, webhooks, notifications | a person or an API needs a synchronous, validated reply, such as "did my approval land?" |

![Update in the console](img/update-rejected.png)

![Update in the event history](img/temporal-ui-update-events.png)

## Timers live on the server

The review deadline is a Temporal Timer kept by the server, so it fires on time even when no worker
is running. See [why that matters](workflow.md#the-review-deadline-is-a-server-side-timer).

## Search attributes

Registered on the dev server in `docker-compose.yml`
(`--search-attribute CaseStatus=Keyword --search-attribute Severity=Keyword`) and upserted by the
workflow on every stage change. Filters to paste into the Temporal UI's Workflows search box:

```text
CaseStatus="PENDING_REVIEW"
CaseStatus IN ("CLOSING", "FILING", "ESCALATING")
Severity="high" AND ExecutionStatus="Running"
CaseStatus IN ("ROLLED_BACK", "INVALID", "ESCALATED")
Severity="high" AND CaseStatus IN ("FILED", "ROLLED_BACK")
```

The third filter finds cases whose outcome is decided but not saved yet. See
[finishing stages](workflow.md#finishing-stages).

![Search attribute filter](img/temporal-ui-search.png)

The console uses `CaseStatus` too: when the worker is down and Queries can't be answered, the case
list still shows the stage, read from the server (marked "no worker").
