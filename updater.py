"""Velopack lifecycle hooks for the Windows installer (shortcuts, update, uninstall)."""
from __future__ import annotations

import sys


def available() -> bool:
    try:
        import velopack  # noqa: F401
        return True
    except Exception:
        return False


def init_app() -> None:
    """VelopackApp.run() — must be the first call in main(), before any CLI parsing.

    Only does something in a frozen build: Velopack hooks (install/update/uninstall)
    pass special arguments to the exe. Running from source is a no-op.
    """
    if not available() or not getattr(sys, "frozen", False):
        return
    try:
        from velopack import App
        App().run()
    except Exception:
        pass
