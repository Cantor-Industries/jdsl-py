"""Shared fixtures. The suite is fast and offline — the LLM is never called."""

from __future__ import annotations

import pytest

from jdsl import config
from jdsl_harness.eval.scripted import ScriptedModel

# The offline scripted model is product code (jdsl_harness.eval) so the eval
# worlds/oracle can import it from an installed wheel. Tests reuse it as
# ``FakeModel`` to keep their existing call sites and the ``fake_model`` fixture.
FakeModel = ScriptedModel


@pytest.fixture
def fake_model():
    """Factory: ``fake_model('{"category": "billing"}')`` -> a FakeModel."""
    return FakeModel


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    """Point config at a temp dir and clear provider env vars, so tests never
    read the real ~/.local/share/recon/auth.json or a real key."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    for env in config.ENV_KEYS.values():
        monkeypatch.delenv(env, raising=False)
    return tmp_path
