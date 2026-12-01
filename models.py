"""Things the worker, the workflow and the CLI all agree on.

UserDecision, UserDecisionSignal, LLMCallInput and PDFGenerationInput mirror the
models in Temporal's durable-AI tutorial (temporalio/edu-ai-workshop-foundations).
"""

from dataclasses import dataclass, field
from enum import StrEnum

TASK_QUEUE = "soc-basics"
MAX_DRAFTS = 4  # at most 3 rewrite/widen/lens rounds, then the case escalates


def workflow_id(alert_id: str) -> str:
    """One case per alert. Same alert -> same workflow id -> no duplicate cases."""
    return f"case-{alert_id}"


@dataclass
class Alert:
    alert_id: str
    rule: str
    host: str
    user: str = ""


@dataclass
class Triage:
    severity: str  # "low" | "high"
    summary: str


class UserDecision(StrEnum):
    WAIT = "WAIT"  # nothing decided yet
    APPROVE = "APPROVE"  # tutorial: KEEP
    REJECT = "REJECT"
    # The tutorial's EDIT, split into three kinds of "try again":
    REWRITE = "REWRITE"  # redraft the report with the analyst's feedback (LLM only)
    WIDEN = "WIDEN"  # re-investigate over a wider time window, then redraft
    LENS = "LENS"  # re-investigate against other MITRE techniques, then redraft


@dataclass
class UserDecisionSignal:
    """What the analyst sends to the waiting workflow."""

    decision: UserDecision
    additional_prompt: str = ""  # REWRITE: feedback, WIDEN: 24h/72h/7d, LENS: T1110, REJECT: reason
    analyst: str = "analyst"  # who decided, for the audit trail


@dataclass
class ToolCall:
    """A (mocked) investigation tool run, asked for by WIDEN or LENS."""

    tool: str  # "widen" | "lens"
    host: str
    arg: str  # "72h" (time window) or "T1110" (MITRE technique id)


@dataclass
class ToolResult:
    tool: str
    arg: str
    finding: str  # paragraph that goes into the next draft
    rows: list[dict] = field(default_factory=list)  # raw results, shown in the console


@dataclass
class Containment:
    """One containment step in SOAR (isolate a host, disable a user). Undone if filing fails."""

    key: str  # idempotency key: case-…-isolate-host
    action: str  # "isolate host" | "disable user"
    target: str


@dataclass
class LLMCallInput:
    prompt: str


@dataclass
class PDFGenerationInput:
    content: str
    filename: str


@dataclass
class CaseInput:
    alert_id: str
    review_timeout_seconds: int = 1800  # no analyst decision by then -> ESCALATED


@dataclass
class CaseStatus:
    alert_id: str
    # NEW TRIAGED INVESTIGATING DRAFTING PENDING_REVIEW CONTAINING FILING
    # while the outcome is saved: CLOSING FILING REJECTING ESCALATING ROLLING_BACK INVALIDATING
    # and finally one of: CLOSED FILED REJECTED ESCALATED ROLLED_BACK INVALID
    status: str
    severity: str = ""
    findings: str = ""
    report: str = ""  # latest LLM draft
    pdf: str = ""  # path of the latest PDF
    drafts: int = 0
    ticket_id: str = ""
    note: str = ""
    review_deadline: str = ""  # ISO time the review timer fires, while PENDING_REVIEW
    history: list[dict] = field(default_factory=list)  # every draft: {n, label, text}
    audit: list[dict] = field(default_factory=list)  # {when, who, what}
    tools: list[ToolResult] = field(default_factory=list)
