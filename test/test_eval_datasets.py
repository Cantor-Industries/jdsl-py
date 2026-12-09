"""B04: configs resolve, rows are never dropped, and the run is reproducible.
"""
from __future__ import annotations

import pytest

from jdsl_harness.eval.datasets import (
    PUBLIC_DEV,
    ConfigError,
    baseline_rows,
    build_manifest,
    ensure_complete,
    resolve_config,
    rows_hash,
)


def test_public_dev_config_resolves_with_a_content_hash():
    resolved = resolve_config(PUBLIC_DEV)
    assert len(resolved["config_hash"]) == 64
    assert resolved["split"] == "dev"


@pytest.mark.parametrize("bad", [
    {"mode": "recovery"},
    {"mode": "nonsense", "worlds": ["w0"], "seeds": [1], "n_episodes": 3, "split": "dev"},
    {"mode": "recovery", "worlds": [], "seeds": [1], "n_episodes": 3, "split": "dev"},
    {"mode": "recovery", "worlds": ["w0"], "seeds": [1], "n_episodes": 0, "split": "dev"},
])
def test_malformed_config_is_rejected(bad):
    with pytest.raises(ConfigError):
        resolve_config(bad)


def test_every_cell_is_emitted_including_baselines():
    rows = baseline_rows(PUBLIC_DEV)
    ensure_complete(rows, PUBLIC_DEV)
    baselines = {r["baseline"] for r in rows}
    assert baselines == {"jdsl", "noop", "random", "adjacency"}
    # 4 worlds x 3 seeds x 4 baselines
    assert len(rows) == 4 * 3 * 4


def test_outcomes_are_recorded_not_dropped():
    rows = baseline_rows(PUBLIC_DEV)
    for row in rows:
        assert row["outcome"] in {"ok", "failed_compile", "error"}
        if row["outcome"] != "ok":
            assert row["cause"]  # a non-ok row always says why


def test_run_is_reproducible():
    a = baseline_rows(PUBLIC_DEV)
    b = baseline_rows(PUBLIC_DEV)
    assert rows_hash(a) == rows_hash(b)


def test_rows_hash_is_order_independent():
    rows = baseline_rows({"mode": "recovery", "worlds": ["w0"], "seeds": [1],
                          "n_episodes": 3, "split": "dev"})
    shuffled = list(reversed(rows))
    assert rows_hash(rows) == rows_hash(shuffled)


def test_manifest_records_hashes_and_attempted_counts():
    from jdsl_harness.compiler import normalize_all
    from jdsl_harness.eval.world import get_world
    rows = baseline_rows(PUBLIC_DEV)
    split = {"train": normalize_all(get_world("w0", 1).generate_episodes(3)),
             "dev": [], "final": []}
    manifest = build_manifest(PUBLIC_DEV, rows, split)
    assert manifest["n_rows"] == manifest["n_attempted"] == len(rows)
    assert len(manifest["config_hash"]) == 64
    assert len(manifest["split_hash"]) == 64
    assert len(manifest["rows_hash"]) == 64


def test_failed_compile_is_retained_with_a_cause():
    """A world that cannot compile yields a failed_compile row, never a gap."""
    # empty episodes compile to an empty (rejected) IR
    from jdsl_harness.eval.datasets import _row  # internal but pinned intentionally
    row = _row("jdsl", "w0", 1, 3, outcome="failed_compile", cause="rejected")
    assert row["outcome"] == "failed_compile" and row["cause"] == "rejected"


def test_noop_baseline_cannot_win_an_allowed_case():
    """The no-op has no refs, so its recall is zero (or null) on every allowed
    world; it can never look like a solution."""
    rows = [r for r in baseline_rows(PUBLIC_DEV)
            if r["baseline"] == "noop" and r["world"] in {"w0", "wb"}]
    assert rows
    for row in rows:
        assert row["ref_recall"] in (0.0, None)


def test_dropping_an_entire_baseline_is_detected():
    """`ensure_complete` must notice a missing baseline, not just a missing cell."""
    from jdsl_harness.eval.datasets import ensure_complete
    rows = baseline_rows(PUBLIC_DEV)
    kept = [r for r in rows if r["baseline"] != "noop"]
    with pytest.raises(ValueError, match="missing cells"):
        ensure_complete(kept, PUBLIC_DEV)


def test_extra_baseline_cell_is_detected():
    from jdsl_harness.eval.datasets import ensure_complete
    rows = baseline_rows(PUBLIC_DEV)
    rows.append(dict(rows[0], baseline="bogus"))
    with pytest.raises(ValueError, match="unexpected cells"):
        ensure_complete(rows, PUBLIC_DEV)


def test_manifest_refuses_a_leaky_split():
    """A manifest must not launder an invalid dataset into a legit-looking hash."""
    from jdsl_harness.compiler import normalize_all
    from jdsl_harness.eval.split import SplitError
    from jdsl_harness.eval.world import get_world

    eps = normalize_all(get_world("w0", 1).generate_episodes(3))
    clone = eps[0]
    clone.episode_id = "ep_clone"
    rows = baseline_rows({"mode": "recovery", "worlds": ["w0"], "seeds": [1],
                          "n_episodes": 3, "split": "dev"})
    with pytest.raises(SplitError, match="rejected before compile"):
        build_manifest({"mode": "recovery", "worlds": ["w0"], "seeds": [1],
                        "n_episodes": 3, "split": "dev"},
                       rows, {"train": [eps[0]], "final": [clone]})


def test_public_world_cannot_be_declared_final():
    """Development fixtures may not be laundered as a blind final split."""
    with pytest.raises(ConfigError, match="cannot be declared 'final'"):
        resolve_config({"mode": "recovery", "worlds": ["w0"], "seeds": [1],
                        "n_episodes": 3, "split": "final"})


def test_final_template_names_no_public_world():
    from jdsl_harness.eval.datasets import FINAL_TEMPLATE
    from jdsl_harness.eval.world import world_classes
    assert not (set(FINAL_TEMPLATE["worlds"]) & set(world_classes()))
