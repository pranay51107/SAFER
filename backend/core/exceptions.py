"""Shared exceptions for SAFER contracts and component coordination."""


class SAFERError(Exception):
    """Base exception for Module B SAFER."""


class SAFERContractError(SAFERError):
    """Raised when a shared data contract is invalid at a component boundary."""


class DuplicateValidationError(SAFERError):
    """Raised when a validation ID has already been processed."""


class InsufficientEvidenceError(SAFERError):
    """Raised when reconciliation lacks sufficient evidence."""


class IneligibleAgentError(SAFERError):
    """Raised when an agent is not eligible to contribute."""


class InfeasibleDecisionError(SAFERError):
    """Raised when a reconciliation cannot produce a valid decision."""

