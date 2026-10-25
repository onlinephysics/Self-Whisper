"""
Self-Whisper Windows Startup Registration.

Manages the per-user Windows Run registry entry
(`HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`) so Self-Whisper can
optionally start automatically when the user logs into Windows.
No administrator privileges are required.
"""

import os
import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "Self-Whisper"


def get_launch_command() -> str:
    """Builds the command line written to the Windows Run registry key."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    # Running from source: prefer pythonw.exe next to sys.executable for windowless launch.
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    interp = pythonw if pythonw.exists() else exe
    return f'"{interp}" -m self_whisper'


def is_startup_enabled() -> bool:
    """Returns True if Self-Whisper is registered in HKCU Run."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ
        ) as key:
            val, _ = winreg.QueryValueEx(key, APP_VALUE_NAME)
            return bool(val and str(val).strip())
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_startup_enabled(enabled: bool, command: str = None) -> bool:
    """Enables or disables Launch at Windows Startup. Returns True on success."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                cmd = command or get_launch_command()
                winreg.SetValueEx(key, APP_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        print(f"[Startup] Could not update startup registry: {e}")
        return False
