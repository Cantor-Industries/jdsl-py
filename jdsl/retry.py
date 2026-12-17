"""Bounded retry with effect-safety rules (P48).

Retrying is only safe when a duplicate cannot change the outcome. Reads and
idempotent writes may be retried up to the run's retry allowance. A
non-idempotent write that fails ambiguously (for example a timeout after the
request may have reached the host) must NOT be retried unless:

* the caller supplies an idempotency key the host honours, or
* a state-reconciliation callback reports whether the write committed.

Every attempt is checked against the run budget *before* dispatch, and an
ambiguous failure records an uncertain effect so the result is not mistaken for
proof that nothing happened.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from jdsl.context import RunContext

T = TypeVar("T")

DEFAULT_RETRY_ON: tuple[type[BaseException], ...] = (TimeoutError, ConnectionError, OSError)


class BudgetExceeded(RuntimeError):
    """The per-run dispatch budget was exhausted before an attempt."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"run budget exceeded: {reason}")
        self.reason = reason


class AmbiguousEffectError(RuntimeError):
    """An effectful call failed ambiguously and was not retried.

    The write may have committed. Callers must reconcile state rather than
    assuming no effect happened.
    """

    def __init__(self, message: str, cause: BaseException) -> None:
        super().__init__(message)
        self.__cause__ = cause


@dataclass(frozen=True)
class RetryPolicy:
    """How many transient failures may be retried. Zero means one attempt."""
    max_retries: int = 0
    retry_on: tuple[type[BaseException], ...] = DEFAULT_RETRY_ON
    backoff_seconds: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.max_retries, int) or isinstance(self.max_retries, bool) \
                or self.max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")
        if self.backoff_seconds < 0:
            raise ValueError("backoff_seconds must be non-negative")


def call_with_retry(
    ctx: RunContext,
    fn: Callable[[], T],
    *,
    kind: str = "tool",
    effect: bool = False,
    idempotent: bool | None = None,
    idempotency_key: str | None = None,
    reconcile: Callable[[], tuple[bool, Any]] | None = None,
    policy: RetryPolicy | None = None,
    node_id: str | None = None,
    tool: str | None = None,
) -> T:
    """Call ``fn`` with a pre-dispatch budget check and bounded retries.

    ``equivalence``: a read-only call defaults to idempotent; an effectful call
    must pass ``idempotent=True`` or an ``idempotency_key`` before it may be
    retried after an ambiguous failure. A non-idempotent effect without either
    is allowed one attempt; an ambiguous failure records an uncertain effect and
    raises :class:`AmbiguousEffectError`. Supplying ``reconcile`` post-failure can
    resolve whether the effect committed: ``(True, value)`` returns that value
    without retrying, ``(False, None)`` permits a retry.
    """
    if idempotent is None:
        idempotent = not effect
    if effect and not idempotent and idempotency_key is None and reconcile is None:
        retry_allowed = False
    else:
        retry_allowed = True
    active = policy or RetryPolicy(max_retries=ctx.budget.max_retries)
    attempts = 0
    while True:
        if not ctx.reserve_call(kind, effect=effect, node_id=node_id):
            raise BudgetExceeded(ctx.budget_exceeded or "budget_exhausted")
        attempts += 1
        try:
            return fn()
        except active.retry_on as err:
            ambiguous = effect and not idempotent and idempotency_key is None
            if ambiguous:
                ctx.record_uncertain_effect(
                    node_id=node_id, tool=tool or getattr(fn, "__name__", "call"),
                    reason="ambiguous_effect_failure", detail=str(err))
            if ambiguous and reconcile is not None:
                try:
                    committed, value = reconcile()
                except Exception as reconcile_error:  # noqa: BLE001 - cannot establish state
                    raise AmbiguousEffectError(
                        "effect failed ambiguously and reconciliation failed; "
                        "the write may have committed",
                        reconcile_error) from err
                if committed:
                    return value  # type: ignore[return-value]
            if ambiguous and (not retry_allowed or reconcile is None):
                raise AmbiguousEffectError(
                    "non-idempotent effect failed ambiguously; refusal to retry "
                    "without an idempotency key or state reconciliation", err) from err
            if not retry_allowed:
                raise AmbiguousEffectError(
                    "non-idempotent effect failed ambiguously; refusal to retry",
                    err) from err
            if attempts > active.max_retries:
                raise
            if active.backoff_seconds:
                time.sleep(active.backoff_seconds * (2 ** (attempts - 1)))


__all__ = ["AmbiguousEffectError", "BudgetExceeded", "RetryPolicy", "call_with_retry"]
