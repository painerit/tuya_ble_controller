"""Windows autostart via the per-user Run registry key.

Writes ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` pointing at
``pythonw.exe main.py --minimized`` so the app starts silently in the tray.

On non-Windows platforms (or if ``winreg`` is unavailable) every function is a
safe no-op returning ``False``.
"""

from __future__ import annotations

import os
import sys

try:  # pragma: no cover - only importable on Windows
    import winreg
except Exception:  # noqa: BLE001
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "TuyaBLEController"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_SCRIPT = os.path.join(PROJECT_ROOT, "main.py")


def _pythonw_path() -> str:
    """Prefer pythonw.exe so no console window appears."""
    exe = sys.executable or ""
    if exe.lower().endswith("python.exe"):
        candidate = exe[:-len("python.exe")] + "pythonw.exe"
        if os.path.exists(candidate):
            return candidate
    base = os.path.dirname(exe)
    candidate = os.path.join(base, "pythonw.exe")
    if os.path.exists(candidate):
        return candidate
    return exe


def command_line() -> str:
    """Full command string registered for autostart.

    Uses ``--autostart`` so the app starts in the tray and waits a few seconds
    for the Windows Bluetooth stack to come up before its first scan. When the
    app is frozen (a packaged .exe) the executable itself is registered.
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --autostart'
    return f'"{_pythonw_path()}" "{MAIN_SCRIPT}" --autostart'


def is_supported() -> bool:
    return winreg is not None and os.name == "nt"


def is_enabled() -> bool:
    if not is_supported():
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            try:
                value, _ = winreg.QueryValueEx(key, APP_REG_NAME)
            except FileNotFoundError:
                return False
            return bool(value)
    except OSError:
        return False


def enable() -> bool:
    if not is_supported():
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, command_line())
        return True
    except OSError:
        return False


def disable() -> bool:
    if not is_supported():
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            try:
                winreg.DeleteValue(key, APP_REG_NAME)
            except FileNotFoundError:
                pass
        return True
    except OSError:
        return False


def set_enabled(enabled: bool) -> bool:
    return enable() if enabled else disable()
