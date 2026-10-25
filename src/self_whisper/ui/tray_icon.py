"""
Self-Whisper System Tray Icon
Provides unobtrusive background execution, quick context menu,
and tray notifications for Windows.
"""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QBrush, QPen
from PyQt6.QtWidgets import QSystemTrayIcon, QMenu


def create_tray_pixmap(is_active: bool = False) -> QPixmap:
    """Generates a high-DPI custom tray icon dynamically (minimalist dark-gray gradient disc + mic)."""
    from PyQt6.QtGui import QLinearGradient
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Background gradient circle
    top = QColor("#f87171") if is_active else QColor("#27272a")
    bottom = QColor("#dc2626") if is_active else QColor("#09090b")
    grad = QLinearGradient(4, 4, 60, 60)
    grad.setColorAt(0.0, top)
    grad.setColorAt(1.0, bottom)
    painter.setBrush(QBrush(grad))
    border_col = QColor("#ef4444") if is_active else QColor("#3f3f46")
    painter.setPen(QPen(border_col, 2))
    painter.drawEllipse(4, 4, 56, 56)

    # Inner mic silhouette
    painter.setBrush(QBrush(QColor("#FAFAFA")))
    painter.setPen(Qt.PenStyle.NoPen)
    # Mic capsule
    painter.drawRoundedRect(25, 16, 14, 24, 7, 7)
    # Mic stand arch
    pen = QPen(QColor("#FAFAFA"), 3)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(20, 24, 24, 20, 0, -180 * 16)
    # Mic stem & base
    painter.drawLine(32, 44, 32, 50)
    painter.drawLine(24, 50, 40, 50)

    painter.end()
    return pixmap


from PyQt6.QtCore import Qt


class SelfWhisperTray(QSystemTrayIcon):
    toggle_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    toggle_hud_requested = pyqtSignal()
    copy_last_requested = pyqtSignal()
    exit_requested = pyqtSignal()
    language_changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

        self.normal_icon = QIcon(create_tray_pixmap(is_active=False))
        self.active_icon = QIcon(create_tray_pixmap(is_active=True))

        self.setIcon(self.normal_icon)
        self.setToolTip("Self-Whisper: Gemini Live Speech-to-Text")

        self._lang_actions = {}
        self._create_menu()
        self.activated.connect(self._on_activated)

    def _create_menu(self):
        menu = QMenu()
        menu.setStyleSheet("""
            QMenu {
                background-color: #09090b;
                color: #fafafa;
                border: 1px solid #27272a;
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 20px;
                border-radius: 5px;
            }
            QMenu::item:selected {
                background-color: #27272a;
                color: #ffffff;
            }
            QMenu::separator {
                height: 1px;
                background: #1f1f23;
                margin: 4px 6px;
            }
        """)

        self.toggle_action = menu.addAction("Toggle Dictation")
        self.toggle_action.triggered.connect(self.toggle_requested.emit)

        self.hud_action = menu.addAction("Toggle Floating Bar")
        self.hud_action.triggered.connect(self.toggle_hud_requested.emit)

        self.copy_last_action = menu.addAction("Copy Last Dictation")
        self.copy_last_action.triggered.connect(self.copy_last_requested.emit)

        menu.addSeparator()

        # Language submenu (no flag emoji: Windows cannot render flag glyphs)
        lang_menu = menu.addMenu("Language Focus")
        self.action_bn_primary = lang_menu.addAction("Bangla + English (bilingual)")
        self.action_bn_only = lang_menu.addAction("Bangla only")
        self.action_en_only = lang_menu.addAction("English only")
        self.action_auto = lang_menu.addAction("Auto detect")

        self._lang_actions = {
            "bn_primary": self.action_bn_primary,
            "bn_only": self.action_bn_only,
            "en_only": self.action_en_only,
            "auto": self.action_auto,
        }
        for mode, act in self._lang_actions.items():
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, m=mode: self.language_changed.emit(m))
        self.set_language_mode("bn_primary")

        menu.addSeparator()

        settings_action = menu.addAction("Settings...")
        settings_action.triggered.connect(self.settings_requested.emit)

        exit_action = menu.addAction("Exit / Quit Self-Whisper")
        exit_action.triggered.connect(self.exit_requested.emit)

        self.setContextMenu(menu)

    def set_language_mode(self, lang_mode: str):
        for mode, act in self._lang_actions.items():
            act.setChecked(mode == lang_mode)

    def show_running_notice(self):
        """One-line hint so users can find the Exit entry (tray overflow included)."""
        try:
            if QSystemTrayIcon.supportsMessages():
                self.showMessage(
                    "Self-Whisper is running",
                    "Right-click this icon and choose Exit to quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    6000,
                )
        except Exception:
            pass

    def set_recording_state(self, is_recording: bool):
        if is_recording:
            self.setIcon(self.active_icon)
            self.setToolTip("Self-Whisper: Recording & Streaming Audio...")
        else:
            self.setIcon(self.normal_icon)
            self.setToolTip("Self-Whisper: Ready (Press Ctrl+Shift+Space)")

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_requested.emit()
