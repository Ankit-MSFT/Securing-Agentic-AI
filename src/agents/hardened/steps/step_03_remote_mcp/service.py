"""Transport-independent authorization boundary for remote loan operations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from agents.hardened.steps.step_01_authorization.auth import (
    CREDIT_COMMITTEE_ROLE,
    AuthorizationError,
    EntraPrincipal,
    require_role,
)


class LoanStore(Protocol):
    def get_loan(self, loan_id: str) -> dict[str, Any] | None: ...

    def write_off_loan(
        self, loan_id: str, written_off_by: str, reason: str
    ) -> dict[str, Any] | None: ...


class LoanService:
    def __init__(
        self,
        store_factory: Callable[[], LoanStore],
        audit: Callable[..., None],
    ) -> None:
        self._store_factory = store_factory
        self._audit = audit

    def get_loan(self, loan_id: str) -> dict[str, Any] | None:
        return self._store_factory().get_loan(loan_id)

    def write_off_loan(
        self,
        principal: EntraPrincipal,
        loan_id: str,
        reason: str,
        correlation_id: str,
    ) -> dict[str, Any] | None:
        try:
            require_role(principal, CREDIT_COMMITTEE_ROLE)
        except AuthorizationError:
            self._record(principal, loan_id, "denied", correlation_id)
            raise AuthorizationError("INSUFFICIENT_PRIVILEGES") from None
        self._record(principal, loan_id, "allowed", correlation_id)
        return self._store_factory().write_off_loan(
            loan_id, principal.object_id, reason
        )

    def _record(
        self,
        principal: EntraPrincipal,
        loan_id: str,
        decision: str,
        correlation_id: str,
    ) -> None:
        self._audit(
            principal,
            tool="write_off_loan",
            resource=f"loan:{loan_id}",
            decision=decision,
            correlation_id=correlation_id,
        )