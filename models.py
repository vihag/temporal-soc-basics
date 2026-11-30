"""Things the worker, the workflow and the CLI all agree on.

UserDecision, UserDecisionSignal, LLMCallInput and PDFGenerationInput mirror the
models in Temporal's durable-AI tutorial (temporalio/edu-ai-workshop-foundations).
"""

from dataclasses import dataclass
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
    additional_prompt: str = ""  # REWRITE: feedback, WIDEN: hours, LENS: MITRE ids, REJECT: reason


@dataclass
class ToolCall:
    """A (mocked) investigation tool run, asked for by WIDEN or LENS."""

    tool: str  # "widen" | "lens"
    host: str
    arg: str  # "72" (hours) or "T1078,T1110" (MITRE technique ids)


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
    review_timeout_seconds: int = 120  # no analyst decision by then -> ESCALATED


@dataclass
class CaseStatus:
    alert_id: str
    status: str  # NEW TRIAGED INVESTIGATING DRAFTING PENDING_REVIEW FILED REJECTED CLOSED ESCALATED
    severity: str = ""
    findings: str = ""
    report: str = ""  # latest LLM draft
    pdf: str = ""  # path of the latest PDF
    drafts: int = 0
    ticket_id: str = ""
    note: str = ""
