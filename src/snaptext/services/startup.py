"""Launch-at-startup toggle via the per-user ``HKCU\\...\\Run`` key.

Settings are the user's intent; the registry value is the truth on the next
launch. :func:`reconcile` aligns the two and also refreshes the command when the
installation path changes.
"""

from __future__ import annotations

import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "SnapText"


class StartupError(RuntimeError):
    """Raised when the startup registry entry cannot be read or written."""


def build_launch_command(executable: str | None = None, *, frozen: bool | None = None) -> str:
    """Command stored in the Run key.

    For a packaged build that is the executable itself. From source, prefer
    ``pythonw.exe`` so no console window appears at login.
    """
    exe = Path(executable) if executable is not None else Path(sys.executable)
    if frozen is None:
        frozen = bool(getattr(sys, "frozen", False))
    if frozen:
        return f'"{exe}"'
    pythonw = exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else exe
    return f'"{launcher}" -m snaptext'


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise StartupError("Launch-at-startup is only supported on Windows")


def read_command(value_name: str = VALUE_NAME) -> str | None:
    """Return the command currently registered for this app, or ``None``."""
    if not IS_WINDOWS:
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            value, _kind = winreg.QueryValueEx(key, value_name)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StartupError(f"could not read startup entry: {exc}") from exc
    return value if isinstance(value, str) else None


def is_enabled(value_name: str = VALUE_NAME) -> bool:
    return read_command(value_name) is not None


def apply(enabled: bool, command: str | None = None, value_name: str = VALUE_NAME) -> None:
    """Write or remove the Run value, then verify the registry matches."""
    _require_windows()
    import winreg

    expected = command or build_launch_command()
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE | winreg.KEY_READ,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, expected)
            else:
                try:
                    winreg.DeleteValue(key, value_name)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        raise StartupError(f"could not update startup entry: {exc}") from exc

    actual = read_command(value_name)
    if enabled and actual != expected:
        raise StartupError("startup entry verification failed after writing")
    if not enabled and actual is not None:
        raise StartupError("startup entry is still present after removal")


def reconcile(enabled: bool, command: str | None = None, value_name: str = VALUE_NAME) -> bool:
    """Align the registry entry with ``enabled``; returns ``True`` if it changed."""
    if not IS_WINDOWS:
        return False
    current = read_command(value_name)
    if enabled:
        desired = command or build_launch_command()
        if current == desired:
            return False
        apply(True, desired, value_name)
        return True
    if current is None:
        return False
    apply(False, value_name=value_name)
    return True
