"""Lightweight protocols for independently testable SAFER components."""

from typing import Any, Protocol
from datetime import datetime

from backend.core.models import (
    AgentTrustState,
    EligibilityCategory,
    EvidenceRecord,
    ReconciliationDecision,
    ValidationRecord,
)


class EvidenceIntelligenceInterface(Protocol):
    def assess(self, evidence: EvidenceRecord, context: list[EvidenceRecord]) -> dict[str, Any]:
        """Assess evidence quality, anomaly status, conflicts, and lineage."""
        ...

    def assess_independence(
        self,
        evidence: list[EvidenceRecord],
    ) -> dict[str, list[str]]:
        """Return independent evidence and correlated evidence cluster membership."""
        ...


class TrustManagerInterface(Protocol):
    def process_validation(
        self,
        agent_id: str,
        validation: ValidationRecord,
        state: AgentTrustState | None = None,
        context: Any | None = None,
    ) -> AgentTrustState:
        """Apply a unique independent validation to an agent trust state."""
        ...

    def get_eligibility(
        self,
        state: AgentTrustState,
    ) -> tuple[float, EligibilityCategory]:
        """Return expected trust and the categorical eligibility result."""
        ...


class LibraReconcilerInterface(Protocol):
    def reconcile(
        self,
        evidence: list[EvidenceRecord],
        trust: dict[str, AgentTrustState],
        logical_timestamp: datetime,
        previous: ReconciliationDecision | None = None,
    ) -> ReconciliationDecision:
        """Produce or revise a LIBRA reconciliation decision."""
        ...


class InputHandlerInterface(Protocol):
    def load_evidence(self) -> list[EvidenceRecord]:
        ...

    def load_validations(self) -> list[ValidationRecord]:
        ...


class StateManagerInterface(Protocol):
    def get_trust(self, agent_id: str) -> AgentTrustState | None:
        ...

    def save_trust(self, state: AgentTrustState) -> None:
        ...

    def get_decision(self, decision_id: str) -> ReconciliationDecision | None:
        ...

    def save_decision(self, decision: ReconciliationDecision) -> None:
        ...


class OutputHandlerInterface(Protocol):
    def publish(self, decision: ReconciliationDecision) -> None:
        ...

