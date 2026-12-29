"""Auto-update wiring through Velopack (https://velopack.io)."""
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


def parse_source(source: str):
    """Return a Velopack source for 'owner/repo', a GitHub URL, or an HTTP feed URL."""
    from velopack import GithubSource, HttpSource

    text = (source or "").strip().rstrip("/")
    if not text:
        raise ValueError("Aucune source de mise à jour configurée (owner/repo GitHub ou URL HTTP).")

    lower = text.lower()
    if lower.startswith("https://github.com/") or lower.startswith("http://github.com/"):
        parts = [part for part in text.split("github.com/", 1)[1].split("/") if part]
        if len(parts) >= 2:
            return GithubSource(f"https://github.com/{parts[0]}/{parts[1]}")
    if lower.startswith("http://") or lower.startswith("https://"):
        return HttpSource(text)
    if text.count("/") == 1:
        owner, repo = (part.strip() for part in text.split("/", 1))
        if owner and repo:
            return GithubSource(f"https://github.com/{owner}/{repo}")
    raise ValueError("Source invalide : utilise 'owner/repo' ou une URL http(s) Velopack.")


def make_manager(source: str):
    from velopack import UpdateManager, UpdateOptions

    options = UpdateOptions(AllowVersionDowngrade=False, MaximumDeltasBeforeFallback=10)
    return UpdateManager(parse_source(source), options, None)


def check_for_updates(source: str):
    """Return (manager, update_info | None)."""
    manager = make_manager(source)
    info = manager.check_for_updates()
    return manager, info


def download_update(manager, info, progress_callback=None) -> None:
    manager.download_updates(info, progress_callback)


def apply_and_restart(manager, info) -> None:
    manager.apply_updates_and_restart(info)
