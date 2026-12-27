"""Constrained DSH SDK bridge."""

from pathlib import Path
from . import sdk_bridge

_ROOT = Path(__file__).resolve().parent.parent / "dsh-runtime"


def available():
    return sdk_bridge.available(_ROOT, "@deepseek-ai/dsh-agent-loop")


def complete(system, user, invoke):
    if not available():
        raise RuntimeError("DSH runtime unavailable")
    return sdk_bridge.complete(_ROOT, "DSH", system, user, invoke)
