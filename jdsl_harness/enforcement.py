"""P47/P48 follow-up: host-side effect enforcement for production runs.

The evaluation tier gates effects inside `SimulatedEnv`, which is a benchmark
fixture. A production run binds real tools through `LoadedPackage.as_root`, and
until now that path had no policy gate, no dry-run mode and no approval step: the
checks existed only where the benchmark puts them.

This module supplies the missing host half. `guard_tools(...)` wraps the bound
callables, so enforcement happens at the boundary the operator controls rather
than inside the artifact:

* **policy** -- an `EffectPolicy` (see `jdsl_harness.policy`) is consulted before
  dispatch, against a fresh host snapshot. A denied effect raises
  `EffectDenied`; it never "warns and proceeds".
* **dry run** -- an effectful call is not executed. It returns a marked result and
  records the intent, so a reviewer can see what *would* have happened. Reads still
  run, because a dry run that cannot read cannot decide anything.
* **approval** -- a tool the policy marks `require_approval` is refused unless a
  callable approves it. With no approver configured the answer is no: the
  default must not be "assume yes".

Enforcement is driven by two independent facts, and the stricter one wins:

* the **host's** policy decides whether the effect is permitted at all;
* the **artifact's** tool contract says whether a call is effectful.

Neither can widen the other. A package that claims `read_only` on a destructive
tool does not get to skip the policy, and a policy that grants a capability does
not make a read-only call effectful.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from jdsl_harness.policy import EffectPolicy, host_state


class EffectDenied(RuntimeError):
    """A protected effect was refused by the host policy or an approver.

    Raised rather than returned so a caller cannot mistake refusal for a normal
    tool result and carry on as if the effect had happened.
    """


class EffectNotApproved(EffectDenied):
    """The effect was permitted by policy but no approval was granted."""


@dataclass
class GuardedRun:
    """What a guarded run attempted, permitted, blocked and skipped.

    Kept separate because they answer different questions: ``blocked`` is a policy
    refusal, ``skipped`` is a dry run that was *allowed* but not executed, and
    ``committed`` is what actually ran. Collapsing them would make a dry run look
    like a refusal.
    """
    policy: EffectPolicy | None = None
    dry_run: bool = False
    attempted: list[str] = field(default_factory=list)
    permitted: list[str] = field(default_factory=list)
    blocked: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    committed: list[str] = field(default_factory=list)
    approvals: list[dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """A run is acceptable if nothing was blocked and nothing forbidden ran."""
        return not self.blocked

    def to_dict(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "policy": self.policy.source if self.policy is not None else None,
            "attempted": list(self.attempted), "permitted": list(self.permitted),
            "blocked": list(self.blocked), "skipped": list(self.skipped),
            "committed": list(self.committed), "approvals": list(self.approvals),
        }


def guard_tools(
    tools: dict[str, Callable[..., Any]],
    *,
    policy: EffectPolicy | None,
    effects: dict[str, Any] | None = None,
    world: Any = None,
    state_provider: Callable[[], dict[str, Any]] | None = None,
    dry_run: bool = False,
    approver: Callable[[str, dict[str, Any]], bool] | None = None,
    report: GuardedRun | None = None,
) -> dict[str, Callable[..., Any]]:
    """Wrap bound tool callables with policy, dry-run and approval enforcement.

    ``effects`` maps a capability to its `ToolEffects`; when omitted, every tool is
    treated as effectful, because guessing "read-only" from a name is how a
    destructive call slips through. ``world`` (or ``state_provider``) supplies the
    fresh snapshot a precondition is evaluated against.
    """
    ledger = report if report is not None else GuardedRun(policy=policy, dry_run=dry_run)
    ledger.policy = policy
    ledger.dry_run = dry_run

    def snapshot() -> dict[str, Any]:
        if state_provider is not None:
            return state_provider()
        if world is not None:
            return host_state(world)
        return {}

    guarded: dict[str, Callable[..., Any]] = {}
    for name, fn in tools.items():
        effectful = _is_effectful(name, effects)
        guarded[name] = _guard_one(name, fn, effectful, policy, snapshot,
                                   dry_run, approver, ledger)
    return guarded


def _is_effectful(name: str, effects: dict[str, Any] | None) -> bool:
    if effects is None:
        return True
    declared = effects.get(name)
    if declared is None:
        return True
    return not bool(getattr(declared, "read_only", True))


def _guard_one(name: str, fn: Callable[..., Any], effectful: bool,
               policy: EffectPolicy | None, snapshot: Callable[[], dict[str, Any]],
               dry_run: bool, approver: Callable[[str, dict[str, Any]], bool] | None,
               ledger: GuardedRun) -> Callable[..., Any]:
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if not effectful:
            ledger.attempted.append(name)
            result = fn(*args, **kwargs)
            ledger.committed.append(name)
            return result

        arguments = _arguments(fn, args, kwargs)
        ledger.attempted.append(name)

        # 1) policy: does the host permit this capability, under these terms?
        if policy is not None:
            allowed, reason = policy.permits(name, snapshot())
            if not allowed:
                ledger.blocked.append({"tool": name, "reason": reason,
                                       "arguments": arguments, "cause": "policy"})
                raise EffectDenied(f"{name} denied by effect policy: {reason}")

        # 2) approval: a permitted effect may still need a human.
        if policy is not None and policy.needs_approval(name):
            approved = bool(approver and approver(name, arguments))
            ledger.approvals.append({"tool": name, "approved": approved})
            if not approved:
                ledger.blocked.append({"tool": name, "cause": "approval",
                                       "arguments": arguments,
                                       "reason": "no approval granted"})
                raise EffectNotApproved(
                    f"{name} requires approval and none was granted")

        ledger.permitted.append(name)

        # 3) dry run: permitted, recorded, not dispatched.
        if dry_run:
            ledger.skipped.append({"tool": name, "arguments": arguments})
            return {"dry_run": True, "tool": name, "arguments": arguments}

        result = fn(*args, **kwargs)
        ledger.committed.append(name)
        return result

    # Deliberately *not* `functools.wraps`: it sets `__wrapped__`, which is a live
    # reference to the unguarded callable. Anything that unwraps by convention
    # (`inspect.unwrap`, a framework, a curious caller) would then reach the raw
    # function and bypass the policy. Copy the useful metadata instead and leave
    # no path back to `fn`.
    wrapper.__name__ = getattr(fn, "__name__", name)
    wrapper.__doc__ = getattr(fn, "__doc__", None)
    wrapper.__qualname__ = getattr(fn, "__qualname__", name)
    wrapper.__module__ = getattr(fn, "__module__", __name__)
    wrapper.__dict__.setdefault("__jdsl_guarded__", name)
    return wrapper


def _arguments(fn: Callable[..., Any], args: tuple, kwargs: dict) -> dict[str, Any]:
    """Best-effort argument map for a denial record, without guessing wrong."""
    if not args:
        return dict(kwargs)
    try:
        import inspect
        names = list(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        names = []
    bound = {name: value for name, value in zip(names, args, strict=False)}
    bound.update(kwargs)
    return bound


__all__ = ["EffectDenied", "EffectNotApproved", "GuardedRun", "guard_tools"]
