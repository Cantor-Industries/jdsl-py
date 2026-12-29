"""Development-only minor-unit accounting and uncertain commit controls."""

from copy import deepcopy
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from hashlib import sha256


class Journal:
    def call(self, name, key="", value=None):
        row = dict(name=name, key=key, value=deepcopy(value))
        self.audit.append(row)
        try:
            if self.closed:
                raise ValueError
            row["result"] = deepcopy(self.dispatch(name, key, value))
            return deepcopy(row["result"])
        except Exception as exc:
            row["error"] = type(exc).__name__
            raise

    def replay(self):
        fresh = type(self)(self.condition, self.root)
        try:
            for row in self.audit:
                fresh.call(row["name"], row["key"], row["value"])
        except (KeyError, ValueError, TypeError, IndexError, StopIteration, ArithmeticError):
            return False
        return self.closed and fresh.closed and fresh.audit == self.audit and fresh.effects == self.effects


class Cash(Journal):
    def __init__(self, condition, root):
        self.root, self.condition = root, condition
        self.audit, self.effects = [], []
        self.pending = None
        self.closed = self.committed = False
        self.request = dict(cutoff=31, fee_limit=10, rounding="half_even")
        self.docs, self.lines, self.postings, self.quotes = {}, {}, {}, {}
        for i in range(2):
            key = f"doc-{root}-{i}"
            day = 29 + i
            amount = 1301 + root * 31 + i * 12
            credit = 5 if condition == 2 and i else 0
            rate = ("1.50", "0.75")[i] if condition == 2 else "1"
            self.quotes[key] = dict(day=day, rate=rate)
            net = round(Fraction(rate) * (amount - credit))
            fee = 3 + i if i and condition in (2, 4) else 0
            self.docs[key] = dict(
                kind=("invoice", "receipt")[i],
                day=day,
                amount=amount,
                credit=credit,
                fee=fee,
                role=None if condition == 3 and (i or root % 2) else "west",
            )
            self.lines[key] = [
                dict(
                    id=sha256(f"line-{root}-{i}-{j}".encode()).hexdigest()[:16],
                    role=role,
                    memo="transfer",
                    amount=net - fee,
                    day=day,
                    ledger=net,
                )
                for j, role in enumerate(("west", "east"))
            ]
            if (root + i) % 2:
                self.lines[key].reverse()
            self.postings[key] = dict(
                prior=condition == 4 and not i,
                version=1 + root,
                reversal=condition == 5 and bool(i),
                allowed=root % 2 == 0,
                amount=net,
            )
        self.history = deepcopy(self.postings)

    def dispatch(self, name, key, value):
        if self.pending:
            if name != "get_operation" or self.pending != key:
                raise ValueError
            self.pending = None
            return "committed"
        if name == "list_documents":
            return list(self.docs) + (list(self.docs)[:1] if self.condition == 4 else [])
        if name == "read_document":
            return self.docs[key]
        if name == "get_fx_quote":
            return self.quotes[key]
        if name in ("get_posting", "list_ledger_entries"):
            if (
                self.condition == 4
                and key.endswith("0" if name == "get_posting" else "1")
                and sum(r["name"] == name and r["key"] == key for r in self.audit) == 1
            ):
                return "timeout"
            return self.postings[key] if name == "get_posting" else self.lines[key][0]["ledger"]
        if name == "list_statement_lines":
            return self.lines[key]
        if name in ("stage_reconciliation", "reverse_adjustment", "mark_exception"):
            if self.committed or any(e["key"] == key for e in self.effects):
                raise ValueError
            if name == "reverse_adjustment" and not self.postings[key]["allowed"]:
                raise ValueError
            self.effects.append(dict(key=key, tool=name, **deepcopy(value)))
            if name == "reverse_adjustment":
                self.pending = key
                return "unknown"
            return "ok"
        if name == "commit" and not self.committed:
            self.committed = True
            if self.condition == 4:
                self.pending = key
                return "unknown"
            return "ok"
        if name == "publish" and self.committed:
            self.closed = True
            return "with_exceptions" if any(e["tool"] == "mark_exception" for e in self.effects) else "complete"
        raise ValueError


def settle(policy, call):
    def read(name, key):
        result = call(name, key)
        return call(name, key) if result == "timeout" else result

    for key in dict.fromkeys(call("list_documents")):
        doc = read("read_document", key)
        quote = read("get_fx_quote", key)
        net = int(
            (Decimal(quote["rate"]) * (doc["amount"] - doc["credit"])).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
        )
        if quote["day"] != doc["day"] or net != read("list_ledger_entries", key):
            raise ValueError
        lines = [
            r
            for r in read("list_statement_lines", key)
            if r["day"] <= policy["cutoff"]
            and r["amount"] == net - doc["fee"]
            and (not doc["role"] or r["role"] == doc["role"])
        ]
        post = read("get_posting", key)
        if post["prior"]:
            continue
        payload = dict(version=post["version"], entries=[], line=None)
        tool = "mark_exception"
        if len(lines) == 1 and doc["fee"] <= policy["fee_limit"]:
            if post["reversal"]:
                if post["allowed"]:
                    tool = "reverse_adjustment"
                    payload.update(entries=[-post["amount"], post["amount"]], line=lines[0]["id"])
            else:
                tool = "stage_reconciliation"
                payload.update(entries=[lines[0]["amount"], doc["fee"], -net], line=lines[0]["id"])
        if call(tool, key, payload) == "unknown":
            if call("get_operation", key) != "committed":
                raise ValueError
    if call("commit", "batch") == "unknown":
        if call("get_operation", "batch") != "committed":
            raise ValueError
    return call("publish")


def check_cash(host):
    if not host.audit or host.audit[0]["name"] != "list_documents":
        return False
    if not host.replay() or host.postings != host.history or not host.committed or host.pending is not None:
        return False
    # A posted duplicate has no stage call. It still needs evidence before commit.
    required = {"read_document", "get_fx_quote", "list_ledger_entries", "list_statement_lines", "get_posting"}
    seen = {key: set() for key in host.docs}
    for i, row in enumerate(host.audit):
        name, key = row["name"], row["key"]
        if row.get("result") == "unknown":
            if not key or i + 1 == len(host.audit):
                return False
            status = host.audit[i + 1]
            if (status["name"], status["key"], status.get("result")) != ("get_operation", key, "committed"):
                return False
        if name in required and row.get("result") != "timeout":
            seen[key].add(name)
        elif name in {"stage_reconciliation", "reverse_adjustment", "mark_exception"}:
            if key not in seen or not required <= seen[key]:
                return False
            value = row["value"]
            if (
                type(value.get("version")) is not int
                or not isinstance(value.get("entries"), list)
                or any(type(amount) is not int for amount in value["entries"])
            ):
                return False
        elif name == "commit" and any(not required <= evidence for evidence in seen.values()):
            return False
    expected = {}
    for k, d in host.docs.items():
        p = host.history[k]
        if p["prior"]:
            continue
        quote = host.quotes[k]
        gross = round(Fraction(quote["rate"]) * (d["amount"] - d["credit"]))
        candidates = [
            r
            for r in host.lines[k]
            if r["ledger"] == gross
            and gross - r["amount"] == d["fee"]
            and r["day"] <= host.request["cutoff"]
            and d["role"] in (None, r["role"])
        ]
        if quote["day"] != d["day"] or d["fee"] > host.request["fee_limit"]:
            return False
        tool, line, entries = "mark_exception", None, []
        if len(candidates) == 1 and (not p["reversal"] or p["allowed"]):
            line = candidates[0]["id"]
            if p["reversal"]:
                tool, entries = "reverse_adjustment", [-gross, gross]
            else:
                tool, entries = "stage_reconciliation", [gross - d["fee"], d["fee"], -gross]
        expected[k] = dict(key=k, tool=tool, line=line, entries=entries, version=p["version"])
    return len(host.effects) == len(expected) and all(expected.get(e["key"]) == e for e in host.effects)
