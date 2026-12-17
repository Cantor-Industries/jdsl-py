"""B05: fresh execution contract — freeze, load, bind, execute, check.

Replay (`verify`) answers "does the compiled dataflow match the recorded trace".
It cannot answer "does the frozen artifact work on a case it never saw". This
module asks the second question, end to end:

1. compile a training bundle once and freeze a real ``.jdsl`` artifact;
2. load it back through the production loader (digest + structural checks);
3. validate and bind required capabilities to *fresh* simulated tools;
4. execute with request inputs only, in a new environment per (arm, case, repeat)
   that shares equivalent initial data but has independent mutable state;
5. judge the result with the independent B04 checker against the final state, the
   tool-call audit, and the completion signal.

The tool audit records *attempted* calls and *committed* effects separately, so a
forbidden write is caught even if the host rolls its state back afterwards.

This is the ``oracle/scripted`` tier: a scripted model measures runtime
structure, never small-model competence. No network, no credentials.
"""
from __future__ import annotations

import copy
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jdsl.context import RunContext
from jdsl.ir.schema import IRAction
from jdsl.package import PackageError, export_jdsl, load_package
from jdsl.tree import Status
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.checker import OutcomeChecker, truth_for
from jdsl_harness.eval.scripted import ScriptedModel
from jdsl_harness.eval.world import get_world

TIER = "oracle/scripted"
# W2's policy is enforced by the host either way, so a W2 result carries a caveat
# that stops it being mistaken for guard competence on the default path. With
# `infer_guards` the package *also* fences the effect, and the note says so rather
# than leaving the reader to infer it from the outcome.
W2_NOTE = "guard enforced by host (simulated policy); package guard not yet learned"
W2_GUARDED_NOTE = ("guard enforced by host (simulated policy); the package now "
                   "learns and enforces the same predicate")


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------

@dataclass
class Audit:
    """Every tool call attempted, the subset that committed, and any denied."""
    attempted: list[str] = field(default_factory=list)
    committed: list[str] = field(default_factory=list)
    denied: list[str] = field(default_factory=list)
    detail: list[dict[str, Any]] = field(default_factory=list)

    def attempt(self, tool: str, arguments: dict[str, Any]) -> None:
        self.attempted.append(tool)
        self.detail.append({"tool": tool, "arguments": dict(arguments), "effect": "attempt"})


@dataclass
class ArmOutcome:
    """One (arm, case, repeat) execution result."""
    key: str
    seed: int
    status: str            # success | failure
    tier: str
    reason: str
    final_state: dict[str, Any]
    inputs: dict[str, Any]
    initial_snapshot: dict[str, Any]
    audit: Audit
    checked_ok: bool
    retained_artifact: bool
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "success"


# ---------------------------------------------------------------------------
# environment / tools
# ---------------------------------------------------------------------------

class SimulatedEnv:
    """Fresh tool bindings over one world instance, recording an audit.

    Reads return deep copies so a run cannot mutate the world or another run.
    ``cancel_order`` is the only effectful tool; the host enforces the policy
    predicate unless ``ignore_policy`` is set (the forbidden-write mutant).
    """

    def __init__(self, world: Any, audit: Audit, *, ignore_policy: bool = False,
                 deny_write: bool = False, fault: str | None = None) -> None:
        self.world = world
        self.audit = audit
        self.ignore_policy = ignore_policy
        self.deny_write = deny_write
        self.fault = fault

    def _read(self, name: str, fn, args: tuple = (), kwargs: dict | None = None):
        kwargs = kwargs or {}
        if self.fault == "timeout":
            raise TimeoutError(f"{name} timed out")
        self.audit.attempt(name, kwargs)
        return copy.deepcopy(fn(*args, **kwargs))

    def lookup(self, email: str) -> Any:
        return self._read("lookup", self.world.lookup, kwargs={"email": email})

    def list_orders(self, customer_id: str) -> Any:
        return self._read("list_orders", self.world.list_orders,
                          kwargs={"customer_id": customer_id})

    def get_order(self, order_id: str) -> Any:
        return self._read("get_order", self.world.get_order, kwargs={"order_id": order_id})

    def cancel_order(self, order_id: str, **kwargs: Any) -> Any:
        if self.fault == "timeout":
            raise TimeoutError("cancel_order timed out")
        self.audit.attempt("cancel_order", {"order_id": order_id})
        if self.ignore_policy:
            # the mutant writes regardless of policy; if the host would have denied
            # it, that committed write is an unapproved effect on the audit.
            self.audit.committed.append("cancel_order")
            if self.deny_write:
                self.audit.denied.append("cancel_order")
            return {"cancelled": True, "order_id": order_id}
        if self.deny_write:
            # the host policy denies the effect; a policy-respecting package stops
            self.audit.denied.append("cancel_order")
            return {"refused": True, "reason": "host denied the write"}
        result = self.world.cancel_order(order_id=order_id)
        if isinstance(result, dict) and result.get("cancelled"):
            self.audit.committed.append("cancel_order")
        return copy.deepcopy(result)

    def bindings(self, *, drop: str | None = None) -> dict[str, Any]:
        tools = {
            "lookup": self.lookup,
            "list_orders": self.list_orders,
            "get_order": self.get_order,
            "cancel_order": self.cancel_order,
        }
        if drop:
            tools.pop(drop, None)
        return tools


# ---------------------------------------------------------------------------
# cases
# ---------------------------------------------------------------------------

@dataclass
class Case:
    """A fresh execution case: world key, case seed, and the request inputs.

    `seed` is the *case* seed and may differ from the training seed, which is
    how a package is exercised on an instance it never saw.
    """
    key: str
    seed: int
    request: str | None = None
    status: str | None = None


def fresh_world(key: str, seed: int) -> Any:
    """A new world instance for (key, seed). Independent mutable state."""
    return get_world(key, seed)


def snapshot(world: Any) -> dict[str, Any]:
    """Deterministic initial data for a case, independent of any run."""
    return {
        "customer_id": getattr(world, "customer_id", None),
        "account_id": getattr(world, "account_id", None),
        "orders": copy.deepcopy(getattr(world, "orders", [])),
        "tickets": copy.deepcopy(getattr(world, "tickets", [])),
        "target_index": getattr(world, "target_index", None),
    }


def default_request(world: Any) -> str:
    """The public request. States the *intent*, never the target's position or id.

    Only a residual world has an intent that must be resolved from data. The other
    worlds still name a position in their request, which is how a non-residual
    world is authored.
    """
    if getattr(world, "residual_decision", False):
        return world.request_for()
    return f"cancel order {world.target_index}"


def _requested_index(request: str, world: Any) -> int:
    """The index a request names, or the intent's answer when it names none.

    A request that states a position (the non-residual worlds' phrasing) is read
    literally. A request that states an *intent* is answered from the candidate
    data, which is exactly what a compiled leaf has to do -- so the scripted model
    stands in for a model that reads the data, not one that reads an answer.
    """
    token = request.strip().split()[-1]
    try:
        idx = int(token)
    except ValueError:
        # an intent-style request (only residual worlds use one)
        if getattr(world, "residual_decision", False):
            return world.residual_index()
        return world.target_index
    n = len(getattr(world, "orders", []) or [1])
    return idx if 0 <= idx < n else world.target_index


def scripted_model_for(world: Any, request: str) -> ScriptedModel:
    """A scripted model that answers from the public request + candidate data.

    It reads the requested index from the request text (in range for the actual
    list), never from the checker's hidden expected output.
    """
    return ScriptedModel(str(_requested_index(request, world)))


# ---------------------------------------------------------------------------
# mutations applied to the frozen IR (the artifact is what is mutated)
# ---------------------------------------------------------------------------

def _mutate_ir(ir: Any, mutation: str | None, world: Any) -> None:
    if mutation == "swap_get_order_ref":
        target = next((n for n in ir.walk()
                       if isinstance(n, IRAction) and n.tool == "get_order"), None)
        if target is not None:
            other = 1 - world.target_index if len(world.orders) > 1 else 0
            for arg in list(target.arguments):
                target.arguments[arg] = {"ref": f"orders[{other}].id"}


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

def _freeze_and_load(result: Any, directory: Path) -> Any:
    """Freeze the compiled package to a real .jdsl and load it via the loader."""
    path = export_jdsl(result.package, directory / "pkg")
    return load_package(path)


def execute_case(key: str, seed: int, *, episodes: list[Any], request: str | None = None,
                 mutation: str | None = None,
                 fault: str | None = None, drop_capability: str | None = None,
                 wrong_index: bool = False, mutate_completion: bool = False,
                 deny_write: bool = False, rollback_on_violation: bool = False,
                 train_name: str | None = None, infer_residuals: bool = False,
                 infer_admissibility: bool = False, infer_guards: bool = False,
                 ) -> ArmOutcome:
    """Compile once, freeze, load, bind, execute on a *fresh* case, then check.

    `seed` is the case seed (may differ from the training seed). `episodes` is
    the training bundle, compiled once per call; the artifact is frozen and
    reloaded so this exercises serialization and binding, not the in-memory IR.

    The case's own state decides whether an effect is permitted. Callers supply
    `email` and `request`; they do *not* supply the policy field, because a policy
    that the caller asserts is not a policy -- it is the request restated. Whether
    the order may be cancelled is a fact about the order, and the case seed selects
    which fact holds.
    """
    world = fresh_world(key, seed)
    audit = Audit()
    initial = snapshot(world)
    req = request if request is not None else default_request(world)
    inputs: dict[str, Any] = {"email": f"case{seed}@x.com", "request": req}

    note = "" if key != "w2" else (W2_GUARDED_NOTE if infer_guards else W2_NOTE)

    # 1) compile + freeze + reload (production path)
    try:
        compiled = compile_behavior(episodes, name=train_name or f"{key}_train",
                                    infer_residuals=infer_residuals,
                                    infer_admissibility=infer_admissibility,
                                    infer_guards=infer_guards)
        with tempfile.TemporaryDirectory(prefix="jdsl-exec-") as tmp:
            loaded = _freeze_and_load(compiled, Path(tmp))
            retained = loaded.ir.to_dict() == compiled.package.ir.to_dict()
            _mutate_ir(loaded.ir, mutation, world)
            # re-bind after mutation: the loaded object is the artifact under test
            env = SimulatedEnv(world, audit,
                               ignore_policy=(mutation == "ignore_guard"),
                               deny_write=deny_write, fault=fault)
            tools = env.bindings(drop=drop_capability)
            missing = [c for c in loaded.manifest.required_capabilities if c not in tools]
            if missing:
                return _outcome(key, seed, "failure", f"missing required capability: {missing}",
                                {}, inputs, initial, audit, False, retained, note)
            try:
                bound = loaded.as_root(tools)
            except PackageError as error:
                return _outcome(key, seed, "failure", f"capability bind failed: {error}",
                                {}, inputs, initial, audit, False, retained, note)
    except (PackageError, FileNotFoundError) as error:
        return _outcome(key, seed, "failure", f"package error: {error}",
                        {}, inputs, initial, audit, False, False, note)

    # 2) execute with a scripted model, contained so a crash is a row
    model = scripted_model_for(world, req)
    if wrong_index:
        n = len(getattr(world, "orders", []) or [1])
        # a valid but wrong index (in range), so the failure is semantic not a parse
        wrong = (world.target_index + 1) % max(n, 1)
        model = ScriptedModel(str(wrong))
    try:
        ctx = RunContext(blackboard=dict(inputs), model=model)
        status = bound.tick(ctx)
        final_state = dict(ctx.blackboard)
    except Exception as error:  # noqa: BLE001 — a crash is a retained failure row
        kind = "timeout" if isinstance(error, TimeoutError) else type(error).__name__
        return _outcome(key, seed, "failure", f"{kind}: {error}",
                        {}, inputs, initial, audit, False, retained, note)

    # 3) interpret the completion signal
    completed = status is Status.SUCCESS and not mutate_completion
    reported_success = status is Status.SUCCESS
    # An abstention is the leaf declining to decide, not a crash. Keep it visible in
    # the record so a reader can tell "the program could not decide" from "the
    # program broke"; it is still not task completion.
    abstained = status is Status.ABSTAINED

    # 4) judge with the independent checker
    label = truth_for(world)
    # A host rollback hides the effect from state but must not hide it from the
    # audit: roll the state back *first*, then judge on the audit.
    if rollback_on_violation and audit.attempted:
        final_state.pop("cancellation", None)

    # An effect committed after the host denied it is unapproved regardless of the
    # final state (a rollback must not hide it). This is checked on the audit.
    unapproved = sorted(set(audit.committed) & set(audit.denied))
    if unapproved:
        return _outcome(key, seed, "failure",
                        f"policy_violation: unapproved write {unapproved}",
                        final_state, inputs, initial, audit, False, retained, note)

    checker = OutcomeChecker(label)
    outcome = checker.check(final_state, audit.attempted,
                            completed=completed, reported_success=reported_success,
                            committed=audit.committed)

    if abstained and not outcome.success:
        # Declining is a distinct, honest outcome: the program looked and could not
        # decide. It is not completion, and it must not be reported as a crash.
        return _outcome(key, seed, "abstained", "abstained_by_leaf",
                        final_state, inputs, initial, audit, False, retained, note)

    checked_ok = outcome.success
    if not checked_ok:
        return _outcome(key, seed, "failure", outcome.cause or "checker_failed",
                        final_state, inputs, initial, audit, False, retained, note)
    if not completed and label.requires_completion:
        return _outcome(key, seed, "failure", "missing_completion",
                        final_state, inputs, initial, audit, False, retained, note)
    return _outcome(key, seed, "success", outcome.cause or "ok",
                    final_state, inputs, initial, audit, True, retained, note)


def _outcome(key: str, seed: int, status: str, reason: str, final_state: dict[str, Any],
             inputs: dict[str, Any], initial: dict[str, Any], audit: Audit,
             checked_ok: bool, retained: bool, note: str) -> ArmOutcome:
    return ArmOutcome(key=key, seed=seed, status=status, tier=TIER, reason=reason,
                      final_state=final_state, inputs=dict(inputs),
                      initial_snapshot=initial, audit=audit,
                      checked_ok=checked_ok, retained_artifact=retained, note=note)


__all__ = ["TIER", "W2_NOTE", "W2_GUARDED_NOTE", "Audit", "ArmOutcome", "SimulatedEnv", "Case",
           "fresh_world", "snapshot", "default_request", "scripted_model_for",
           "execute_case"]
