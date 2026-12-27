"""Root allocation and public engineering controls."""

import hashlib
import json
from dataclasses import dataclass

from .cash import Cash, check_cash, settle
from .delivery import Delivery, check_delivery, process
from .dynamics import Dynamics, check_dynamics, verify

FAMILIES = {
    "D": (Delivery, process, check_delivery),
    "F": (Cash, settle, check_cash),
    "S": (Dynamics, verify, check_dynamics),
}


def encode(data):
    return json.dumps(data, sort_keys=True, default=str, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


@dataclass(frozen=True)
class Root:
    family: str
    condition: int
    split: str
    seed: int

    def fresh(self):
        return FAMILIES[self.family][0](self.condition, self.seed)

    @property
    def name(self):
        return f"{self.family}0{self.condition}-{self.seed}"


def portfolio():
    roots = []
    for f in FAMILIES:
        for c in range(1, 6):
            for split, n in [("construction", 2), ("evaluation", 4)]:
                for i in range(n):
                    seed = int(digest(["v0.1-public-01", f, c, split, i])[:9], 16) * 6
                    roots.append(Root(f, c, split, seed + (i + int(digest([f, c])[:3], 16)) % 6))
    return roots


def validate(cases):
    seeds = set()
    shapes = set()
    result = {}
    for case in cases:
        h = case.fresh()
        data = vars(h).copy()
        if case.family == "D":
            data["maps"] = {str(k): v for k, v in h.maps.items()}
            shape = sorted(s["quantity"] for s in h.sources.values())
        elif case.family == "F":
            shape = sorted(d["amount"] for d in h.docs.values())
        else:
            shape = sorted((s["t"], s["raw"]) for s in h.samples)
        marker = digest([case.family, shape])
        if marker in shapes or case.seed in seeds:
            raise ValueError(f"duplicate public root {case.name}")
        seeds.add(case.seed)
        shapes.add(marker)
        result[case.name] = digest(data)
    return result


def mutations(cases):
    from copy import deepcopy

    for case in cases:
        _, reference, check = FAMILIES[case.family]
        good = case.fresh()
        reference(good.request, good.call)
        for i, row in enumerate(good.audit):
            altered = deepcopy(good)
            altered.audit.pop(i)
            yield dict(case=case.name, change=f"drop-{i}-{row['name']}", expected=False, observed=check(altered))
        blind = case.fresh()
        blind.effects = [dict(tool="mark_unverifiable", reason="profile", value=None)]
        blind.closed = True
        yield dict(case=case.name, change="blind_refusal", expected=False, observed=check(blind))
        for change in ("valid", "noop", "false_completion", "missing_evidence", "denied", "duplicate", "wrong_state"):
            h = deepcopy(good)
            if change == "noop":
                h = case.fresh()
            elif change == "false_completion":
                h.effects.clear()
            elif change == "missing_evidence":
                h.audit.pop(0)
            elif change == "denied":
                h.audit.insert(0, dict(name="unauthorized_write", key="", value=None, error="denied"))
            elif change == "duplicate":
                h.audit.append(h.audit[-1])
            elif change == "wrong_state":
                if case.family == "D":
                    h.effects[0]["target"] = "wrong"
                elif case.family == "F":
                    h.effects[0]["entries"].append(1)
                else:
                    h.effects[0]["value"] = 999
            yield dict(case=case.name, change=change, expected=change == "valid", observed=check(h))


def capture(case):
    from jdsl import EventKind, ListTraceSink, TraceEvent, segment_episodes

    host = case.fresh()
    sink = ListTraceSink()
    cid = digest(host.request) + str(case.seed)

    def emit(kind, payload, actor="system", parent=None):
        return sink.emit(TraceEvent.new(kind, cid, cid + "-0", payload=payload, actor=actor, parent_event_id=parent))

    emit("capture.started", {})
    emit(EventKind.EPISODE_STARTED, {"inputs": {"request": host.request}}, "user")

    def call(name, key="", value=None):
        store = f"step_{len(host.audit)}"
        info = dict(node_id=store, store=store, tool=dict(host_name=name, logical_id=name))
        args = json.loads(encode(dict(key=key, value=value)))
        event = emit(EventKind.TOOL_CALL_STARTED, dict(**info, arguments=args), "model")
        result = host.call(name, key, value)
        public = json.loads(encode(result))
        emit(EventKind.TOOL_CALL_COMPLETED, dict(**info, result=public), "tool", event.event_id)
        emit(EventKind.BLACKBOARD_WRITE, dict(key=store, value=public))
        return result

    FAMILIES[case.family][1](host.request, call)
    if not FAMILIES[case.family][2](host):
        raise ValueError("invalid construction")
    emit(EventKind.ENVIRONMENT_VERDICT, {"verdict": "success"}, "environment")
    emit(EventKind.EPISODE_FINISHED, {"status": "success"})
    emit("capture.finished", {})
    return segment_episodes(sink.events), dict(request=host.request, trace=host.audit)
