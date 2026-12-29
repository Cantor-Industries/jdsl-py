"""D01-only companion to the public family run, using its unchanged model responses."""

import json

from . import b18


def freeze_d01(source, output):
    training = b18.cases()[:2]
    wanted = {c.name: c for c in training}
    rows = {}
    for line in (source / "rows.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["arm"] == "training" and r["case"] in wanted:
            if r["case"] in rows:
                raise ValueError("duplicate training row")
            rows[r["case"]] = r
    if rows.keys() != wanted.keys():
        raise ValueError("missing D01 construction")
    episodes = []
    output.mkdir(exist_ok=False)
    for case in training:
        r = rows[case.name]
        b18._write(output / "rows.jsonl", r, "a")
        if r["success"]:
            host = case.fresh()
            for op in r["audit"]:
                if host.call(op["name"], op["key"], op["value"]) != op["result"]:
                    raise ValueError("unreplayable construction")
            episodes.append(b18.capture(case, host, r["turns"]))
    return b18._build(output, episodes)
