"""Hardware inventory and live performance counters for Windows (stdlib only)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import platform
import re
import struct
import winreg

import core

_BIOS_KEY = r"HARDWARE\DESCRIPTION\System\BIOS"
_CPU_KEY = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
_BASEBOARD_KEY = r"HARDWARE\DESCRIPTION\System\BaseBoard"

_BRANDS = {
    "LENOVO": "Lenovo",
    "HP": "HP",
    "HEWLETT-PACKARD": "HP",
    "ASUSTEK COMPUTER INC.": "ASUS",
    "ASUSTeK COMPUTER INC.": "ASUS",
    "MICRO-STAR INTERNATIONAL CO., LTD.": "MSI",
    "MICRO-STAR INTERNATIONAL CO.,LTD": "MSI",
    "DELL INC.": "Dell",
    "ACER": "Acer",
    "APPLE INC.": "Apple",
    "GIGABYTE TECHNOLOGY CO., LTD.": "Gigabyte",
    "MACHENIKE": "MACHENIKE",
    "MEDION": "Medion",
    "PACKARD BELL": "Packard Bell",
    "SAMSUNG ELECTRONICS CO., LTD.": "Samsung",
    "TOSHIBA": "Toshiba",
}

_ZEN_BY_SERIES = {
    1000: "Zen 1", 2000: "Zen+", 3000: "Zen 2", 4000: "Zen 2",
    5000: "Zen 3", 6000: "Zen 3+", 7000: "Zen 4", 8000: "Zen 4", 9000: "Zen 5",
}


def _reg(path: str, name: str) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return str(value).strip()
    except OSError:
        return ""


def pretty_brand(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    known = _BRANDS.get(text.upper())
    if known:
        return known
    cleaned = re.sub(r"\s*(inc\.?|ltd\.?|co\.,?\s*ltd\.?|corporation|corp\.?)$", "", text, flags=re.IGNORECASE).strip()
    if cleaned.isupper() or cleaned.islower():
        return cleaned.title()
    return cleaned


def cpu_generation(cpu_name: str) -> str:
    """Best-effort generation label from a CPU brand string."""
    name = (cpu_name or "").strip()
    if not name:
        return "—"
    lower = name.lower()

    if "ryzen" in lower:
        match = re.search(r"ryzen\s+(?:ai\s+)?(?:[3579]\s*)?(\d{4})", lower)
        if match:
            series = int(match.group(1)[0]) * 1000
            zen = _ZEN_BY_SERIES.get(series)
            return f"Série {series} ({zen})" if zen else f"Série {series}"
        return "AMD Ryzen"

    if "ultra" in lower and "intel" in lower:
        match = re.search(r"ultra\s+[579]\s+(\d{3})", lower)
        if match:
            return f"Intel Core Ultra (série {match.group(1)[0]})"
        return "Intel Core Ultra"

    intel_core = re.search(r"(?:core\s*)?i([3579])[-\s]?(\d{4,5})", lower)
    if intel_core:
        digits = intel_core.group(2)
        gen = int(digits[0]) if len(digits) == 4 else int(digits[:2])
        suffix = "re" if gen == 1 else "e"
        return f"Intel {gen}{suffix} génération (Core i{intel_core.group(1)})"

    for legacy in ("celeron", "pentium", "atom", "athlon"):
        if legacy in lower:
            return legacy.capitalize()

    return "—"


def _bios_year() -> str:
    date = _reg(_BIOS_KEY, "BIOSReleaseDate")
    match = re.search(r"(19|20)\d{2}", date)
    return match.group(0) if match else ""


def _os_label() -> str:
    try:
        build = int(platform.version().split(".")[2])
    except (IndexError, ValueError):
        build = 0
    if build >= 22000:
        return "Windows 11"
    if build >= 10240:
        return "Windows 10"
    return platform.system() or "Windows"


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


_kernel32 = ctypes.windll.kernel32
_kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
_kernel32.GlobalMemoryStatusEx.restype = wt.BOOL
_kernel32.GetSystemTimes.argtypes = [
    ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME), ctypes.POINTER(_FILETIME),
]
_kernel32.GetSystemTimes.restype = wt.BOOL
_kernel32.GetLogicalProcessorInformationEx.argtypes = [
    wt.DWORD, ctypes.c_void_p, ctypes.POINTER(wt.DWORD),
]
_kernel32.GetLogicalProcessorInformationEx.restype = wt.BOOL


def cpu_counts() -> tuple[int, int]:
    """Return (physical cores, logical threads) without spawning a process."""
    threads = os.cpu_count() or 0
    cores = 0
    try:
        size = wt.DWORD(0)
        # RelationProcessorCore == 0; first call returns the required buffer size.
        _kernel32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
        if size.value:
            buf = ctypes.create_string_buffer(size.value)
            if _kernel32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
                raw = bytes(buf)
                offset = 0
                while offset + 8 <= len(raw):
                    _relationship, struct_size = struct.unpack_from("<II", raw, offset)
                    if struct_size < 8:
                        break
                    cores += 1
                    offset += struct_size
    except Exception:
        cores = 0
    return (cores or threads, threads)


def _ft_to_int(ft: _FILETIME) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


def memory_status() -> dict:
    status = _MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {"total": 0, "used": 0, "pct": 0.0}
    total = int(status.ullTotalPhys)
    available = int(status.ullAvailPhys)
    used = max(0, total - available)
    return {
        "total": total,
        "used": used,
        "pct": (used / total * 100.0) if total else 0.0,
    }


def disk_totals() -> dict:
    drives = core.list_drives()
    fixed = [d for d in drives if d["kind"] == "Disque local"] or drives
    total = sum(int(d["total"]) for d in fixed)
    used = sum(int(d["used"]) for d in fixed)
    return {
        "total": total,
        "used": used,
        "count": len(fixed),
        "pct": (used / total * 100.0) if total else 0.0,
    }


class PerformanceSampler:
    """CPU usage from GetSystemTimes deltas + live memory from GlobalMemoryStatusEx."""

    def __init__(self) -> None:
        self._prev: tuple[int, int, int] | None = None
        self._last_cpu = 0.0

    def _times(self) -> tuple[int, int, int] | None:
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        if not _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return (_ft_to_int(idle), _ft_to_int(kernel), _ft_to_int(user))

    def sample(self) -> dict:
        now = self._times()
        if now is not None:
            if self._prev is not None:
                idle_delta = now[0] - self._prev[0]
                total_delta = (now[1] - self._prev[1]) + (now[2] - self._prev[2])
                if total_delta > 0:
                    busy = 1.0 - idle_delta / total_delta
                    self._last_cpu = max(0.0, min(100.0, busy * 100.0))
            self._prev = now
        mem = memory_status()
        return {
            "cpu_pct": self._last_cpu,
            "ram_pct": mem["pct"],
            "ram_used": mem["used"],
            "ram_total": mem["total"],
        }


def collect_static() -> dict:
    """Static hardware summary shown under the drives grid."""
    manufacturer = pretty_brand(_reg(_BIOS_KEY, "SystemManufacturer") or _reg(_BASEBOARD_KEY, "BaseBoardManufacturer"))
    model = _reg(_BIOS_KEY, "SystemProductName") or _reg(_BASEBOARD_KEY, "BaseBoardProduct")
    if not model or model.lower() in ("system product name", "default string", "to be filled by o.e.m."):
        model = _reg(_BIOS_KEY, "SystemFamily") or model
    cpu_name = _reg(_CPU_KEY, "ProcessorNameString")
    cores, threads = cpu_counts()
    core_txt = f"{cores} cœur(s) / {threads} thread(s)" if cores else "—"
    disk = disk_totals()
    mem = memory_status()
    return {
        "manufacturer": manufacturer or "—",
        "model": model or "—",
        "cpu_name": cpu_name or "—",
        "cpu_generation": cpu_generation(cpu_name),
        "cpu_cores": core_txt,
        "bios_year": _bios_year() or "—",
        "bios_vendor": _reg(_BIOS_KEY, "BIOSVendor"),
        "bios_version": _reg(_BIOS_KEY, "BIOSVersion"),
        "os_name": _os_label(),
        "ram_total": mem["total"],
        "disk_total": disk["total"],
        "disk_used": disk["used"],
        "disk_pct": disk["pct"],
        "disk_count": disk["count"],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(collect_static(), ensure_ascii=False, indent=2))
    sampler = PerformanceSampler()
    sampler.sample()
    import time
    time.sleep(0.5)
    print(sampler.sample())
