"""Constrained PI SDK bridge."""

from pathlib import Path
from . import sdk_bridge

_ROOT = Path(__file__).resolve().parent.parent / "pi-runtime"


def available():
    return sdk_bridge.available(_ROOT, "@earendil-works/pi-agent-core")


def complete(system, user, invoke):
    if not available():
        raise RuntimeError("PI runtime unavailable")
    return sdk_bridge.complete(_ROOT, "PI", system, user, invoke)
