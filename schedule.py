"""Windows Task Scheduler integration for the automatic cache cleanup."""
from __future__ import annotations

import locale
import os
import subprocess
import sys

TASK_NAME = "NettoyeurDeDisque-AutoClean"
CREATE_NO_WINDOW = 0x08000000


def runner_command() -> str:
    """Command line that runs the headless auto-clean (installed exe or source)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --auto-clean'
    script = os.path.abspath(getattr(sys.modules.get("__main__"), "__file__", "main.py"))
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    interpreter = pythonw if os.path.isfile(pythonw) else sys.executable
    return f'"{interpreter}" "{script}" --auto-clean'


def _run(args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, errors="replace",
            encoding=locale.getpreferredencoding(False) or "utf-8",
            creationflags=CREATE_NO_WINDOW, timeout=30,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def task_exists() -> bool:
    code, _ = _run(["schtasks", "/Query", "/TN", TASK_NAME])
    return code == 0


def task_details() -> str:
    code, output = _run(["schtasks", "/Query", "/TN", TASK_NAME, "/FO", "LIST"])
    if code != 0:
        return ""
    lines = []
    for line in output.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            if key in ("Next Run Time", "Status", "Schedule Type", "Start Time", "Start Date", "Days"):
                lines.append(f"{key} {value.strip()}")
    return " · ".join(lines)


def create_task(frequency: str, time_txt: str, weekday: str = "MON") -> tuple[bool, str]:
    """Register the scheduled auto-clean task. Returns (ok, message)."""
    if frequency not in ("daily", "weekly"):
        return False, "Fréquence invalide"
    try:
        hour_s, minute_s = time_txt.split(":")
        hour, minute = int(hour_s), int(minute_s)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError:
        return False, "Heure invalide (format HH:MM)"
    if frequency == "weekly" and weekday not in ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"):
        return False, "Jour invalide"
    start_time = f"{hour:02d}:{minute:02d}"
    args = ["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/TR", runner_command(),
            "/SC", "DAILY" if frequency == "daily" else "WEEKLY", "/ST", start_time,
            "/RL", "HIGHEST"]
    if frequency == "weekly":
        args += ["/D", weekday]
    code, output = _run(args)
    if code == 0:
        label = "quotidien" if frequency == "daily" else f"hebdomadaire ({weekday})"
        return True, f"Tâche planifiée créée : {label} à {start_time}."
    return False, output.strip() or f"schtasks a échoué (code {code})"


def delete_task() -> tuple[bool, str]:
    if not task_exists():
        return True, "Aucune tâche planifiée à supprimer."
    code, output = _run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    if code == 0:
        return True, "Tâche planifiée supprimée."
    return False, output.strip() or f"schtasks a échoué (code {code})"
