"""Read-only checks of the retained evidence. No builds or dispatches."""
import hashlib
import json
from pathlib import Path

base=Path(__file__).parent
def read(name):
    return json.loads((base/name).read_text())

def sha(name):
    return hashlib.sha256((base/name).read_bytes()).hexdigest()

def check():
    manifest=read("manifest.json")
    assert read("before.json")==read("after.json")==manifest["source"]
    assert sha("source.patch")==manifest["source"]["diff_sha256"]
    assert not any(manifest["conflicts"].values())
    seeds={r["seed"] for r in manifest["evaluation"]}
    assert len(seeds)==20
    controls={}
    for key in "ABC":
        summary=read("summary.json")[key]
        record=read(key+"/records.json")
        roots={r["root"] for r in record}
        assert len(roots)==len(record)==summary["roots"]
        assert all(len(r["episode"])==34 for r in record)
        training={r["root"]:r["record"] for r in record}
        if key=="A":
            controls=training
        assert all(training[k]==v for k,v in controls.items())
        ledger=read(key+"/support.json")
        assert sum(g["eligible"] for g in ledger)==summary["eligible"]
        for gate in ledger:
            pos,neg=map(set,[gate["positive"],gate["negative"]])
            assert pos.isdisjoint(neg) and pos|neg<=roots
            assert len(pos)==len(gate["positive"]) and len(neg)==len(gate["negative"])
            if gate["eligible"]:
                assert len(pos)>=2 and len(neg)>=1 and len(pos|neg)>=3 and not gate["checks"]["problems"]
        rows=[json.loads(line) for line in (base/key/"grid/runs.jsonl").read_text().splitlines()]
        assert len(rows)==len({r["run_id"] for r in rows})==20 and {r["seed"] for r in rows}==seeds
        if summary["hash"]:
            assert sha(key+"/A8.jdsl")==summary["hash"]
            assert read(key+"/verification.json")["status"]=="passed"
        for r in rows:
            assert r["arm"]=="A8" and r["repeat"]==0
            assert r["initial_state_hash"]==manifest["fingerprints"][r["condition"]+"-"+str(r["seed"])]
            if not summary["hash"]:
                assert not r["executed"] and not r["audit"] and not r["effects"] and summary["accuracy"] is None
            else:
                assert r["artifact"]==summary["hash"] and r["executed"]
                assert r["success"] and len(r["effects"])==1 and r["audit"][-1]["name"]=="publish"
                assert r["audit"][-1]["result"]==r["terminal"]
                assert r["effects"][0]["tool"]==("stage_result" if r["terminal"]=="complete" else "mark_unverifiable")
        print(key, len(rows), "rows verified")
if __name__=="__main__":
    check()
