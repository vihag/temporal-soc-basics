"""Things the worker, the workflow and the CLI all agree on."""

from dataclasses import dataclass

TASK_QUEUE = "soc-basics"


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


@dataclass
class Decision:
    approve: bool
    analyst: str
    reason: str = ""


@dataclass
class CaseInput:
    alert_id: str
    approval_timeout_seconds: int = 120  # no human answer by then -> ESCALATED


@dataclass
class CaseStatus:
    alert_id: str
    status: str  # NEW, TRIAGED, INVESTIGATING, PENDING_APPROVAL, FILED, REJECTED, CLOSED, ESCALATED
    severity: str = ""
    findings: str = ""
    ticket_id: str = ""
    note: str = ""
