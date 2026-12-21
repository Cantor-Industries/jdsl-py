"""Explicit boundary installed before deterministic offline A5 fixture execution.

This is a transport-disabled development shim, not a claim of OS sandboxing or
security for hostile Python. Generic generated code requires an independently
provided OS process/network boundary before it is admitted.
"""
from __future__ import annotations

import socket
from typing import Any


def install_offline_transport_boundary() -> None:
    def blocked(*args: Any, **kwargs: Any) -> None:
        raise OSError("A5 offline development boundary prohibits network operations")
    socket.socket = blocked  # type: ignore[assignment,misc]
    socket.create_connection = blocked  # type: ignore[assignment]
    socket.socketpair = blocked  # type: ignore[assignment]
