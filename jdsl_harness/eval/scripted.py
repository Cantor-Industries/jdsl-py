"""Offline scripted model for the evaluation harness (design §0.3: evaluation
code is product code, so it must not depend on the test tree).

A ``LanguageModel``-shaped stub with no provider, no network, and no SDK import.
The worlds/oracle generators run traces through it; tests import it too. It
lives here — not in ``test/conftest.py`` — so ``jdsl_harness.eval`` imports
cleanly from an installed wheel, where no top-level ``test`` package exists.
"""

from __future__ import annotations

from jdsl.context import ModelTurn


class ScriptedModel:
    """A ``LanguageModel``-shaped stub. Scripts replies and records calls.

    Pass one or more reply strings for ``generate`` (predict); they're returned in
    order (the last repeats). Pass ``turns=[ModelTurn, ...]`` to script ``converse``
    (react). Inspect ``.calls`` / ``.converse_calls`` to assert on what was sent.
    """

    def __init__(self, *replies: str, turns: list[ModelTurn] | None = None) -> None:
        self.replies = list(replies) or ["{}"]
        self.turns = list(turns or [])
        self.calls: list[dict] = []
        self.converse_calls: list[dict] = []
        self._i = 0
        self._t = 0

    def generate(self, *, system, messages, model_id=None) -> str:
        self.calls.append({"system": system, "messages": messages, "model_id": model_id})
        reply = self.replies[min(self._i, len(self.replies) - 1)]
        self._i += 1
        return reply

    def converse(self, *, system, messages, tools, model_id=None) -> ModelTurn:
        self.converse_calls.append({"system": system, "messages": messages,
                                    "tools": tools, "model_id": model_id})
        turn = self.turns[min(self._t, len(self.turns) - 1)]
        self._t += 1
        return turn


__all__ = ["ScriptedModel"]
