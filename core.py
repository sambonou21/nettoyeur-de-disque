"""Core scanning and cleaning logic for Nettoyeur de Disque.

No UI imports here: pure filesystem/Windows helpers so the scanning engine
can be reused from a CLI, tests, or the PySide6 interface.
"""
from __future__ import annotations

import ctypes
import glob
import hashlib
import os
import shutil
import string
import time
from collections import defaultdict
from typing import Callable, Iterator

CancelFn = Callable[[], bool] | None
ProgressFn = Callable[[int, str], None] | None  # (percent or -1, message)

FILE_ATTRIBUTE_REPARSE_POINT = 0x400
QUICK_HASH_BYTES = 65_536


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def human_size(num: float) -> str:
    sign = "-" if num < 0 else ""
    n = abs(float(num))
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if n < 1024 or unit == "To":
            if unit == "o":
                return f"{sign}{int(n)} o"
            return f"{sign}{n:.1f} {unit}"
        n /= 1024
    return f"{sign}{n:.1f} To"


_kernel32 = ctypes.windll.kernel32
_kernel32.GetVolumeInformationW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p, ctypes.c_uint32,
]
_kernel32.GetVolumeInformationW.restype = ctypes.c_int
_kernel32.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
_kernel32.GetDriveTypeW.restype = ctypes.c_uint


def list_drives() -> list[dict]:
    """Return all mounted Windows logical drives with usage and label."""
    drives: list[dict] = []
    bitmask = _kernel32.GetLogicalDrives()
    for idx, letter in enumerate(string.ascii_uppercase):
        if not (bitmask & (1 << idx)):
            continue
        root = f"{letter}:\\"
        if not os.path.exists(root):
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        vol = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        try:
            ok = _kernel32.GetVolumeInformationW(
                root, vol, 261, None, None, None, fs, 261
            )
        except Exception:
            ok = 0
        drive_kind = _kernel32.GetDriveTypeW(root)
        kind_name = {
            2: "Amovible", 3: "Disque local", 4: "Réseau", 5: "Lecteur CD", 6: "RAM"
        }.get(drive_kind, "Disque")
        label = vol.value.strip() if ok and vol.value.strip() else kind_name
        drives.append({
            "letter": root,
            "letter_short": f"{letter}:",
            "label": label,
            "kind": kind_name,
            "total": usage.total,
            "used": usage.total - usage.free,
            "free": usage.free,
            "pct": (usage.used / usage.total * 100.0) if usage.total else 0.0,
        })
    return drives


def default_scan_root() -> str:
    """Prefer the user profile (safe, no admin, most personal clutter)."""
    profile = os.environ.get("USERPROFILE")
    if profile and os.path.isdir(profile):
        return profile
    drives = [d for d in list_drives() if d["kind"] == "Disque local"]
    if drives:
        return drives[0]["letter"]
    return os.path.abspath(os.sep)


def _is_reparse_dir(entry: os.DirEntry) -> bool:
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True


def iter_files(root: str, cancel: CancelFn = None) -> Iterator[tuple[str, int]]:
    """Yield (path, size) for every regular file below root.

    Iterative (no recursion limit), skips junctions/symlinks, swallows
    permission errors so a locked system folder never aborts a scan.
    """
    if os.path.isfile(root):
        try:
            yield root, os.path.getsize(root)
        except OSError:
            pass
        return
    stack = [root]
    while stack:
        if cancel and cancel():
            return
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if cancel and cancel():
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not _is_reparse_dir(entry):
                                stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            size = entry.stat(follow_symlinks=False).st_size
                            yield entry.path, size
                    except OSError:
                        continue
        except (PermissionError, OSError):
            continue


def dir_size(root: str, cancel: CancelFn = None) -> int:
    total = 0
    for _, size in iter_files(root, cancel):
        total += size
    return total


# --------------------------------------------------------------------------
# Large files
# --------------------------------------------------------------------------

def find_large_files(
    root: str,
    min_size: int,
    limit: int = 300,
    progress: ProgressFn = None,
    cancel: CancelFn = None,
) -> tuple[list[dict], int]:
    """Return (largest files >= min_size sorted desc, total files walked)."""
    results: list[dict] = []
    walked = 0
    for path, size in iter_files(root, cancel):
        walked += 1
        if progress and walked % 500 == 0:
            progress(-1, f"{walked:,} fichiers analysés…".replace(",", " "))
        if size >= min_size:
            try:
                mtime = os.stat(path).st_mtime
            except OSError:
                mtime = 0.0
            results.append({"path": path, "size": size, "mtime": mtime})
    results.sort(key=lambda item: item["size"], reverse=True)
    return results[:limit], walked


# --------------------------------------------------------------------------
# Duplicates
# --------------------------------------------------------------------------

def _hash_file(path: str, limit: int | None = None, cancel: CancelFn = None) -> str | None:
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            remaining = limit
            while True:
                if cancel and cancel():
                    return None
                chunk_size = 64 * 1024 if remaining is None else min(64 * 1024, remaining)
                if chunk_size <= 0:
                    break
                block = handle.read(chunk_size)
                if not block:
                    break
                digest.update(block)
                if remaining is not None:
                    remaining -= len(block)
                    if remaining <= 0:
                        break
    except OSError:
        return None
    return digest.hexdigest()


def find_duplicates(
    root: str,
    min_size: int = 1_000_000,
    progress: ProgressFn = None,
    cancel: CancelFn = None,
) -> list[dict]:
    """Find byte-identical files: group by size -> quick hash -> full sha256.

    Returns groups sorted by wasted space desc:
        {size, count, wasted, hash, files: [{path, size, mtime}]}
    """
    by_size: dict[int, list[str]] = defaultdict(list)
    walked = 0
    for path, size in iter_files(root, cancel):
        walked += 1
        if progress and walked % 500 == 0:
            progress(-1, f"{walked:,} fichiers listés…".replace(",", " "))
        if size >= min_size:
            by_size[size].append(path)
    if cancel and cancel():
        return []

    candidates = [(size, paths) for size, paths in by_size.items() if len(paths) > 1]
    total = sum(len(paths) for _, paths in candidates)
    done = 0
    groups: list[dict] = []

    for size, paths in candidates:
        quick: dict[str, list[str]] = defaultdict(list)
        for path in paths:
            if cancel and cancel():
                return groups
            digest = _hash_file(path, QUICK_HASH_BYTES, cancel)
            done += 1
            if digest:
                quick[digest].append(path)
            if progress and done % 25 == 0:
                pct = int(done * 45 / max(1, total))
                progress(pct, f"Empreinte rapide {done}/{total}…")
        check_total = sum(len(v) for v in quick.values() if len(v) > 1)
        checked = 0
        for same_quick in quick.values():
            if len(same_quick) < 2:
                continue
            full: dict[str, list[str]] = defaultdict(list)
            for path in same_quick:
                if cancel and cancel():
                    return groups
                digest = _hash_file(path, None, cancel)
                checked += 1
                if digest:
                    full[digest].append(path)
                if progress and check_total:
                    pct = 45 + int(checked * 55 / check_total)
                    progress(pct, f"Vérification complète {checked}/{check_total}…")
            for digest, identical in full.items():
                if len(identical) < 2:
                    continue
                files = []
                for path in identical:
                    try:
                        mtime = os.stat(path).st_mtime
                    except OSError:
                        mtime = 0.0
                    files.append({"path": path, "size": size, "mtime": mtime})
                groups.append({
                    "size": size,
                    "count": len(identical),
                    "wasted": size * (len(identical) - 1),
                    "hash": digest,
                    "files": files,
                })
    groups.sort(key=lambda group: group["wasted"], reverse=True)
    return groups


# --------------------------------------------------------------------------
# Cache / temp targets
# --------------------------------------------------------------------------

def _expand(pattern: str) -> list[str]:
    pattern = os.path.expandvars(os.path.expanduser(pattern))
    return [p for p in glob.glob(pattern) if os.path.exists(p)]


def cache_categories() -> list[dict]:
    """Known disposable Windows locations, grouped by family."""
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    temp = os.environ.get("TEMP") or os.path.join(local, "Temp")
    windows = os.environ.get("WINDIR", r"C:\Windows")

    browser_paths: list[str] = []
    browser_globs = [
        os.path.join(local, r"Google\Chrome\User Data\*\Cache"),
        os.path.join(local, r"Google\Chrome\User Data\*\Code Cache"),
        os.path.join(local, r"Google\Chrome\User Data\*\GPUCache"),
        os.path.join(local, r"Google\Chrome\User Data\*\Service Worker\CacheStorage"),
        os.path.join(local, r"Google\Chrome\User Data\*\Service Worker\ScriptCache"),
        os.path.join(local, r"Microsoft\Edge\User Data\*\Cache"),
        os.path.join(local, r"Microsoft\Edge\User Data\*\Code Cache"),
        os.path.join(local, r"Microsoft\Edge\User Data\*\GPUCache"),
        os.path.join(local, r"Microsoft\Edge\User Data\*\Service Worker\CacheStorage"),
        os.path.join(local, r"BraveSoftware\Brave-Browser\User Data\*\Cache"),
        os.path.join(local, r"BraveSoftware\Brave-Browser\User Data\*\Code Cache"),
        os.path.join(local, r"BraveSoftware\Brave-Browser\User Data\*\GPUCache"),
        os.path.join(local, r"Opera Software\Opera Stable\Cache"),
        os.path.join(local, r"Opera Software\Opera Stable\Code Cache"),
        os.path.join(local, r"Opera Software\Opera GX Stable\Cache"),
        os.path.join(local, r"Mozilla\Firefox\Profiles\*\cache2"),
    ]
    for pattern in browser_globs:
        browser_paths.extend(_expand(pattern))

    categories = [
        {
            "key": "temp_user",
            "label": "Fichiers temporaires utilisateur",
            "desc": "Le dossier %TEMP% de votre session : résidus d'installateurs, logs, extractions.",
            "paths": _expand(temp),
            "admin": False,
        },
        {
            "key": "temp_windows",
            "label": "Fichiers temporaires Windows",
            "desc": "Temporaires partagés du système (C:\\Windows\\Temp).",
            "paths": _expand(os.path.join(windows, "Temp")),
            "admin": False,
        },
        {
            "key": "browser",
            "label": "Caches des navigateurs",
            "desc": "Chrome, Edge, Brave, Opera, Firefox — images et scripts mis en cache.",
            "paths": sorted(set(browser_paths)),
            "admin": False,
        },
        {
            "key": "thumbnails",
            "label": "Vignettes de l'Explorateur",
            "desc": "Miniatures en cache (thumbcache_*.db), régénérées à la demande.",
            "paths": _expand(os.path.join(local, r"Microsoft\Windows\Explorer\thumbcache_*.db")),
            "admin": False,
        },
        {
            "key": "inetcache",
            "label": "Cache Internet Windows",
            "desc": "Cache WinINet partagé par les applications Windows.",
            "paths": _expand(os.path.join(local, r"Microsoft\Windows\INetCache")),
            "admin": False,
        },
        {
            "key": "crashdumps",
            "label": "Rapports de plantage",
            "desc": "CrashDumps et rapports d'erreurs Windows (WER).",
            "paths": _expand(os.path.join(local, "CrashDumps"))
            + _expand(os.path.join(program_data, r"Microsoft\Windows\WER\ReportQueue"))
            + _expand(os.path.join(program_data, r"Microsoft\Windows\WER\ReportArchive")),
            "admin": False,
        },
        {
            "key": "dev_caches",
            "label": "Caches développeur (npm, pip)",
            "desc": "Archives téléchargées par npm et pip ; se retéléchargent au besoin.",
            "paths": _expand(os.path.join(local, "npm-cache")) + _expand(os.path.join(local, r"pip\Cache")),
            "admin": False,
        },
        {
            "key": "update_cache",
            "label": "Cache Windows Update",
            "desc": "Fichiers de mise à jour téléchargés (C:\\Windows\\SoftwareDistribution\\Download).",
            "paths": _expand(os.path.join(windows, r"SoftwareDistribution\Download")),
            "admin": True,
        },
    ]
    return categories


# --------------------------------------------------------------------------
# Protection rules
# --------------------------------------------------------------------------
# Substrings matched against every path segment (lowercased). Anything matching
# is never measured as reclaimable and never deleted by cache cleaning: temps
# of running editors, IDEs, terminals and toolchains are active work files.
PROTECTED_KEYWORDS = (
    "opencode",
    "vscode",
    "visual studio",
    "cursor",
    "jetbrains",
    "pycharm",
    "webstorm",
    "intellij",
    "phpstorm",
    "goland",
    "rider",
    "android",
    "gradle",
    "maven",
    "nuget",
    "msbuild",
    "dotnet",
    "go-build",
    "cargo",
    "rustc",
    "unity",
    "unreal",
    "node-gyp",
    "npm-",
    "yarn",
    "pnpm",
    "electron",
    "python",
    "pip-",
    "uv-",
    "bun-",
    "deno",
    "tmp-",  # generic temp dirs created by our own tools
    "windsurf",
    "zed",
    "sublime",
    "atom",
    "vim",
    "emacs",
    "gitkraken",
    "sourcetree",
    "fork-",
)

DEFAULT_MIN_AGE_HOURS = 24.0


def is_protected(path: str, extra_dirs: tuple[str, ...] | list[str] = ()) -> bool:
    """True when a path must never be touched by cache cleaning."""
    norm = os.path.normcase(os.path.normpath(path))
    for root in extra_dirs:
        if not root:
            continue
        base = os.path.normcase(os.path.normpath(root)).rstrip("\\/")
        if norm == base or norm.startswith(base + os.sep):
            return True
    for segment in norm.split(os.sep):
        for keyword in PROTECTED_KEYWORDS:
            if keyword in segment:
                return True
    return False


def _normalize_exts(excluded_exts) -> frozenset[str]:
    result: set[str] = set()
    for item in excluded_exts or ():
        ext = str(item).strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = "." + ext
        result.add(ext)
    return frozenset(result)


def _keep_protected(
    path: str,
    min_age_hours: float,
    extra_dirs: tuple[str, ...] | list[str],
    now: float | None = None,
    excluded_exts: frozenset[str] = frozenset(),
) -> bool:
    """True when a file is too recent or sits in a protected location."""
    if is_protected(path, extra_dirs):
        return True
    if excluded_exts:
        _, ext = os.path.splitext(path)
        if ext.lower() in excluded_exts:
            return True
    if min_age_hours and min_age_hours > 0:
        try:
            mtime = os.stat(path).st_mtime
        except OSError:
            return True  # cannot stat -> cannot prove it is safe to remove
        current = time.time() if now is None else now
        if current - mtime < min_age_hours * 3600.0:
            return True
    return False


def measure_paths(
    paths: list[str],
    cancel: CancelFn = None,
    min_age_hours: float = 0.0,
    extra_dirs: tuple[str, ...] | list[str] = (),
    excluded_exts=(),
) -> tuple[int, int, int]:
    """Return (reclaimable_bytes, reclaimable_count, protected_count).

    With min_age_hours > 0 and extra_dirs set, files that the cleaner would
    refuse to delete are excluded from the byte total and counted separately.
    """
    total = 0
    count = 0
    protected = 0
    now = time.time()
    exts = _normalize_exts(excluded_exts)
    for path in paths:
        if cancel and cancel():
            break
        if os.path.isfile(path):
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if _keep_protected(path, min_age_hours, extra_dirs, now, exts):
                protected += 1
            else:
                total += size
                count += 1
        elif os.path.isdir(path):
            for file_path, size in iter_files(path, cancel):
                if _keep_protected(file_path, min_age_hours, extra_dirs, now, exts):
                    protected += 1
                else:
                    total += size
                    count += 1
    return total, count, protected


def clean_cache_paths(
    paths: list[str],
    cancel: CancelFn = None,
    progress: ProgressFn = None,
    min_age_hours: float = DEFAULT_MIN_AGE_HOURS,
    extra_dirs: tuple[str, ...] | list[str] = (),
    excluded_exts=(),
) -> dict:
    """Permanently delete eligible cache files but keep root folders.

    Protection rules (all enforced before any unlink):
    - locked files (in use by a running app) are skipped;
    - files modified less than ``min_age_hours`` ago are skipped;
    - paths matching PROTECTED_KEYWORDS, inside ``extra_dirs`` or with an
      extension listed in ``excluded_exts`` are skipped.
    Returns {freed, deleted, skipped, bytes_skipped, protected, protected_bytes}.
    """
    freed = 0
    deleted = 0
    skipped = 0
    skipped_bytes = 0
    protected = 0
    protected_bytes = 0
    now = time.time()
    exts = _normalize_exts(excluded_exts)

    for root in paths:
        if cancel and cancel():
            break
        if os.path.isfile(root):
            if _keep_protected(root, min_age_hours, extra_dirs, now, exts):
                protected += 1
                continue
            try:
                size = os.path.getsize(root)
                os.remove(root)
                freed += size
                deleted += 1
            except OSError:
                skipped += 1
            continue
        if not os.path.isdir(root):
            continue
        for current, dirs, files in os.walk(root, topdown=False, followlinks=False):
            if cancel and cancel():
                break
            for name in files:
                if cancel and cancel():
                    break
                path = os.path.join(current, name)
                if _keep_protected(path, min_age_hours, extra_dirs, now, exts):
                    protected += 1
                    try:
                        protected_bytes += os.path.getsize(path)
                    except OSError:
                        pass
                    continue
                try:
                    size = os.path.getsize(path)
                    os.remove(path)
                    freed += size
                    deleted += 1
                except OSError:
                    skipped += 1
                    try:
                        skipped_bytes += os.path.getsize(path)
                    except OSError:
                        pass
                if progress and deleted % 200 == 0:
                    progress(-1, f"{deleted} fichiers supprimés…".replace(",", " "))
            for name in dirs:
                path = os.path.join(current, name)
                if is_protected(path, extra_dirs):
                    continue
                try:
                    os.rmdir(path)  # only removes empty protected-aware dirs
                except OSError:
                    pass
    return {
        "freed": freed,
        "deleted": deleted,
        "skipped": skipped,
        "bytes_skipped": skipped_bytes,
        "protected": protected,
        "protected_bytes": protected_bytes,
    }


# --------------------------------------------------------------------------
# Folder tree (treemap)
# --------------------------------------------------------------------------

def folder_children(root: str, cancel: CancelFn = None, progress: ProgressFn = None) -> dict:
    """One level of a folder with recursive sizes for each child."""
    items: list[dict] = []
    try:
        with os.scandir(root) as it:
            entries = list(it)
    except (PermissionError, OSError):
        return {"name": os.path.basename(root.rstrip("\\/")) or root, "path": root, "size": 0, "children": []}

    for index, entry in enumerate(entries):
        if cancel and cancel():
            break
        if progress and index % 5 == 0:
            progress(-1, f"Analyse de {entry.name[:40]}…")
        try:
            if entry.is_dir(follow_symlinks=False):
                if _is_reparse_dir(entry):
                    continue
                size = dir_size(entry.path, cancel)
                items.append({"name": entry.name, "path": entry.path, "size": size, "is_dir": True})
            elif entry.is_file(follow_symlinks=False):
                size = entry.stat(follow_symlinks=False).st_size
                items.append({"name": entry.name, "path": entry.path, "size": size, "is_dir": False})
        except OSError:
            continue
    items.sort(key=lambda item: item["size"], reverse=True)
    return {
        "name": os.path.basename(root.rstrip("\\/")) or root,
        "path": root,
        "size": sum(item["size"] for item in items),
        "children": items,
    }


# --------------------------------------------------------------------------
# One-click full scan + headless auto-clean
# --------------------------------------------------------------------------

def rules_from_settings(settings: dict) -> tuple[float, list[str], list[str]]:
    """Extract (min_age_hours, extra_dirs, excluded_exts) from a config dict."""
    min_age = float(settings.get("min_age_hours", DEFAULT_MIN_AGE_HOURS))
    extra = list(settings.get("protected_dirs", []))
    exts = list(settings.get("excluded_extensions", []))
    return min_age, extra, exts


def scan_full(
    settings: dict,
    large_root: str | None = None,
    large_min_bytes: int = 200 * 1024 * 1024,
    large_limit: int = 25,
    progress: ProgressFn = None,
    cancel: CancelFn = None,
) -> dict:
    """Measure every cache category under the active rules and list large files."""
    min_age, extra, exts = rules_from_settings(settings)
    categories = cache_categories()
    cache: dict[str, tuple[int, int, int]] = {}
    for index, cat in enumerate(categories):
        if cancel and cancel():
            break
        if progress:
            progress(int(index * 70 / max(1, len(categories))), f"Cache : {cat['label']}")
        cache[cat["key"]] = measure_paths(
            cat["paths"], cancel, min_age_hours=min_age, extra_dirs=extra, excluded_exts=exts
        )
    root = large_root or default_scan_root()
    if progress:
        progress(72, f"Grands fichiers dans {root}…")
    large_files: list[dict] = []
    walked = 0
    if not (cancel and cancel()):
        large_files, walked = find_large_files(
            root, large_min_bytes, limit=large_limit,
            progress=(lambda pct, msg: progress(72 + int(max(0, pct) * 28 / 100), msg)) if progress else None,
            cancel=cancel,
        )
    total_bytes = sum(item[0] for item in cache.values())
    total_files = sum(item[1] for item in cache.values())
    total_protected = sum(item[2] for item in cache.values())
    return {
        "cache": cache,
        "total_bytes": total_bytes,
        "total_files": total_files,
        "total_protected": total_protected,
        "large_files": large_files,
        "large_walked": walked,
        "large_root": root,
    }


def run_auto_clean(settings: dict, log_fn: Callable[[str], None] | None = None) -> dict:
    """Headless cleaning of all cache categories under the active rules."""
    min_age, extra, exts = rules_from_settings(settings)
    categories = cache_categories()
    paths: list[str] = []
    for cat in categories:
        paths.extend(cat["paths"])
    def _log(message: str) -> None:
        if log_fn:
            log_fn(message)
    _log(f"Filtre d'age: {min_age:g} h | dossiers proteges: {len(extra)} | extensions exclues: {len(exts)}")
    result = clean_cache_paths(
        paths, min_age_hours=min_age, extra_dirs=extra, excluded_exts=exts,
        progress=(lambda _pct, msg: _log(msg)) if log_fn else None,
    )
    _log(
        f"Termine: {result['deleted']} supprimes, {human_size(result['freed'])} liberes, "
        f"{result['protected']} proteges, {result['skipped']} verrouilles"
    )
    return result
