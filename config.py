"""Persistent user settings for Nettoyeur de Disque (JSON in %APPDATA%)."""
from __future__ import annotations

import json
import os

DEFAULTS: dict = {
    "theme": "light",              # "light" (default) or "dark"
    "min_age_hours": 24.0,         # never delete cache files modified more recently
    "protected_dirs": [],          # user folders excluded from cache cleaning
    "excluded_extensions": [],     # e.g. [".log", ".psd"] never deleted by the cleaner
    "schedule": {
        "enabled": False,
        "frequency": "daily",      # "daily" or "weekly"
        "time": "03:00",
        "weekday": "MON",          # used when frequency == "weekly"
    },
    "license_key": "",
    "update_source": "sambonou21/nettoyeur-de-disque",  # "owner/repo" (GitHub) or Velopack HTTP feed URL
}


def config_dir() -> str:
    base = os.environ.get("APPDATA") or os.environ.get("USERPROFILE") or os.getcwd()
    folder = os.path.join(base, "NettoyeurDeDisque")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    return folder


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


def _clean_extensions(value) -> list[str]:
    result: list[str] = []
    if not isinstance(value, list):
        return result
    for item in value:
        if not isinstance(item, str):
            continue
        ext = item.strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = "." + ext
        if ext not in result:
            result.append(ext)
    return result


def _clean_schedule(value) -> dict:
    merged = dict(DEFAULTS["schedule"])
    if not isinstance(value, dict):
        return merged
    merged["enabled"] = bool(value.get("enabled", False))
    if value.get("frequency") in ("daily", "weekly"):
        merged["frequency"] = value["frequency"]
    time_txt = value.get("time")
    if isinstance(time_txt, str):
        parts = time_txt.split(":")
        try:
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                merged["time"] = f"{hour:02d}:{minute:02d}"
        except ValueError:
            pass
    if value.get("weekday") in ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"):
        merged["weekday"] = value["weekday"]
    return merged


def load() -> dict:
    data = dict(DEFAULTS)
    data["protected_dirs"] = []
    data["excluded_extensions"] = []
    data["schedule"] = dict(DEFAULTS["schedule"])
    try:
        with open(config_path(), "r", encoding="utf-8") as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return data
    if not isinstance(stored, dict):
        return data
    if stored.get("theme") in ("light", "dark"):
        data["theme"] = stored["theme"]
    try:
        age = float(stored.get("min_age_hours", DEFAULTS["min_age_hours"]))
        data["min_age_hours"] = max(0.0, min(age, 24.0 * 365))
    except (TypeError, ValueError):
        pass
    dirs = stored.get("protected_dirs")
    if isinstance(dirs, list):
        data["protected_dirs"] = [str(item) for item in dirs if isinstance(item, str) and item.strip()]
    data["excluded_extensions"] = _clean_extensions(stored.get("excluded_extensions"))
    data["schedule"] = _clean_schedule(stored.get("schedule"))
    if isinstance(stored.get("license_key"), str):
        data["license_key"] = stored["license_key"].strip()
    if isinstance(stored.get("update_source"), str) and stored["update_source"].strip():
        data["update_source"] = stored["update_source"].strip()
    return data


def save(data: dict) -> None:
    payload = {
        "theme": data.get("theme", DEFAULTS["theme"]),
        "min_age_hours": float(data.get("min_age_hours", DEFAULTS["min_age_hours"])),
        "protected_dirs": list(data.get("protected_dirs", [])),
        "excluded_extensions": _clean_extensions(data.get("excluded_extensions", [])),
        "schedule": _clean_schedule(data.get("schedule", {})),
        "license_key": str(data.get("license_key", "")).strip(),
        "update_source": str(data.get("update_source", "")).strip(),
    }
    try:
        with open(config_path(), "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass
