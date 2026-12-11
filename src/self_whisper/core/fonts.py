"""Bundled Bengali font registration.

Tiro Bangla shapes Bengali conjuncts (যুক্তাক্ষর) legibly at small UI
sizes, where the system fallback (Nirmala UI) is hard to read. Registering
it via QFontDatabase.addApplicationFont is not enough on its own: when it
is listed after another font in a stack, Qt's system fallback wins for
Bengali glyphs. Entry fields therefore list it first (see
settings_dialog.py), and this module also best-effort registers it as
the Bengali script fallback.

License: SIL Open Font License 1.1 (see assets/fonts/OFL.txt).
"""

import sys
from pathlib import Path

# The QGuiApplication instance the font was registered with. Keyed by
# instance (not a plain bool) because application fonts live in the Qt
# app's font database: if that instance is destroyed and replaced (as in
# tests), the registration must happen again. Holding a reference also
# keeps the instance alive for the process, which is harmless here.
_registered_app = None


def _font_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return (
            Path(meipass)
            / "self_whisper"
            / "assets"
            / "fonts"
            / "TiroBangla-Regular.ttf"
        )
    return (
        Path(__file__).resolve().parent.parent
        / "assets"
        / "fonts"
        / "TiroBangla-Regular.ttf"
    )


def ensure_bengali_font() -> bool:
    """Register the bundled Tiro Bangla font with Qt, once per process.

    Returns True if the font is registered (including repeat calls),
    False if no QGuiApplication exists yet, the bundled file is missing,
    or Qt rejects it. Never raises.
    """
    global _registered_app
    try:
        from PyQt6.QtGui import QFontDatabase, QGuiApplication

        app_instance = QGuiApplication.instance()
        if app_instance is None:
            return False
        if _registered_app is app_instance:
            return True

        font_path = _font_path()
        if not font_path.is_file():
            return False

        font_id = QFontDatabase.addApplicationFont(str(font_path))
        if font_id < 0:
            return False

        try:
            from PyQt6.QtCore import QChar

            QFontDatabase.setApplicationFallbackFontFamilies(
                QChar.Script.Script_Bengali, ["Tiro Bangla"]
            )
        except Exception:
            pass

        _registered_app = app_instance
        return True
    except Exception:
        return False
