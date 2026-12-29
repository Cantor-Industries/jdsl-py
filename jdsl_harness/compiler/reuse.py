"""Conservative reuse checks for action bindings, in addition to trace verification."""

import json
import re


def audit_bindings(ir, *, allowed=None):
    """Only an explicit per-argument protocol enumeration authorizes numeric literals."""
    issues = []
    allowed = allowed or {}

    def literal(value, path, permitted=()):
        if any(type(value) is type(v) and value == v for v in permitted):
            return
        if isinstance(value, dict):
            for k, v in value.items():
                literal(v, f"{path}.{k}")
        elif isinstance(value, list):
            for i, v in enumerate(value):
                literal(v, f"{path}[{i}]")
        elif type(value) in (int, float):
            issues.append(f"{path}: unsupported numeric literal")
        elif isinstance(value, str):
            try:
                parsed = json.loads(value)
            except ValueError:
                try:
                    parsed = float(value)
                except ValueError:
                    return
            literal(parsed, path)

    def visit(item, path, permitted=()):
        if isinstance(item, list):
            for i, child in enumerate(item):
                visit(child, f"{path}[{i}]")
        if not isinstance(item, dict):
            return
        if item.get("type") == "action":
            tool = item["tool"]
            for key, arg in item.get("arguments", {}).items():
                visit(arg, f"{path}.{tool}.{key}", allowed.get((tool, key), ()))
        for k, v in item.items():
            if k == "arguments" and item.get("type") == "action":
                continue
            if k == "const":
                literal(v, path, permitted)
            elif k == "ref" and isinstance(v, str) and re.search(r"\[\s*-?\d+\s*\]", v):
                issues.append(f"{path}: fixed position {v}")
            else:
                visit(v, f"{path}.{k}")

    visit(ir["root"], "root")
    return issues
