"""
Self-Whisper Settings Dialog
Styled with SelfUI Design System (selfstudy.xyz)
Tabbed layout (no scrolling): Connection / Language / Microphone / Shortcuts / Logs.
"""

import json
import tempfile
import urllib.request
from pathlib import Path

from PyQt6.QtCore import Qt, QEvent, QPoint, QRect, QSize, pyqtSignal, QPointF, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon, QPixmap, QPainter, QColor, QBrush, QPen, QPalette, QCursor
from PyQt6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QPushButton,
    QRadioButton,
    QButtonGroup,
    QFrame,
    QMessageBox,
    QCheckBox,
    QProgressBar,
    QSizePolicy,
    QTabWidget,
    QPlainTextEdit,
    QListWidget,
    QApplication,
    QScrollArea,
)

from self_whisper.core.config import config
from self_whisper.core.fonts import ensure_bengali_font
from self_whisper.audio.capture import list_input_devices, AudioCaptureEngine
from self_whisper.transcription.gemini_live import (
    MODEL_PRESETS,
    TONE_MODES,
    is_live_model,
    is_live_transcribe_model,
    preset_for_models,
    preset_models,
    resolve_plan_from_models,
)


def create_mic_pixmap(size: int = 22, bg: str = "#27272a") -> QPixmap:
    """Minimalist dark-gray gradient disc with a crisp white vector mic glyph."""
    from PyQt6.QtGui import QLinearGradient
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)
    # backdrop dark-gray gradient disc with 1px subtle border
    grad = QLinearGradient(0, 0, 0, s)
    grad.setColorAt(0.0, QColor("#27272a"))
    grad.setColorAt(1.0, QColor("#09090b"))
    p.setBrush(QBrush(grad))
    p.setPen(QPen(QColor("#3f3f46"), 1.2))
    p.drawEllipse(1, 1, size - 2, size - 2)
    # mic capsule
    white = QBrush(QColor("#FAFAFA"))
    cap_w, cap_h = s * 0.26, s * 0.44
    p.setBrush(white)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(
        int((s - cap_w) / 2), int(s * 0.16), int(cap_w), int(cap_h),
        int(cap_w / 2), int(cap_w / 2),
    )
    # arch
    pen = QPen(QColor("#FAFAFA"), max(2, int(s * 0.07)))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(int(s * 0.24), int(s * 0.34), int(s * 0.52), int(s * 0.40), 0, -180 * 16)
    # stem + base
    cx = int(s / 2)
    p.drawLine(cx, int(s * 0.72), cx, int(s * 0.80))
    p.drawLine(int(s * 0.36), int(s * 0.80), int(s * 0.64), int(s * 0.80))
    p.end()
    return pixmap


def create_close_pixmap(size: int = 30) -> QPixmap:
    """Bold \u2715 glyph for the titlebar close button.

    Drawn at 2x physical resolution (logical stroke ~2.2px, round caps,
    light ``#fafafa`` on transparent) and tagged with a devicePixelRatio
    of 2, so it stays crisp at larger display scales. Painting is done in
    physical coordinates before the ratio is set.
    """
    scale = 2
    physical = size * scale
    pixmap = QPixmap(physical, physical)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#fafafa"), 2.2 * scale)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    lo = size * 0.32 * scale
    hi = (size - size * 0.32) * scale
    p.drawLine(QPointF(lo, lo), QPointF(hi, hi))
    p.drawLine(QPointF(hi, lo), QPointF(lo, hi))
    p.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def _indicator_image_path(kind: str) -> str:
    """Renders a checkmark/dot PNG for stylesheet checkbox/radio indicators.

    Qt stylesheets cannot draw a glyph by themselves, so a checked indicator
    with only a background change renders as a solid block. These tiny PNGs
    (dark glyph for the light checked box) are generated once per process
    into the temp dir and referenced from the dialog stylesheet.
    """
    path = Path(tempfile.gettempdir()) / f"selfwhisper-{kind}-indicator.png"
    if path.exists():
        return path.as_posix()
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor(0, 0, 0, 0))
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if kind == "check":
        pen = QPen(QColor("#111113"))
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolyline([QPointF(3.0, 8.6), QPointF(6.6, 12.2), QPointF(13.2, 4.2)])
    else:  # radio dot
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#111113")))
        p.drawEllipse(4, 4, 8, 8)
    p.end()
    pixmap.save(str(path), "PNG")
    return path.as_posix()


class _NoWheelComboBox(QComboBox):
    """Combo box that ignores wheel events while its popup is closed, so the
    wheel scrolls the surrounding page instead of changing the selection.
    With the popup open, wheel behaviour is the default (scrolls the list).

    Focus is click-only, and an editable combo's text cursor stays hidden
    until the combo genuinely has focus: hover/wheel must never show the
    focused border or a blinking caret in the text field."""

    def _set_line_edit_cursor_width(self, width):
        line_edit = self.lineEdit()
        if line_edit is None:
            return
        # Qt 6 QLineEdit has no cursorWidth/setCursorWidth (that API exists
        # only on QTextEdit/QPlainTextEdit in Qt 6), so guard the real setter
        # for bindings that provide it and always record the intended width
        # as a dynamic property. The caret itself only paints under focus,
        # so ClickFocus above is what keeps it hidden on hover/wheel.
        setter = getattr(line_edit, "setCursorWidth", None)
        if callable(setter):
            setter(width)
        line_edit.setProperty("cursorWidth", width)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._set_line_edit_cursor_width(0)

    def setEditable(self, editable):
        super().setEditable(editable)
        # Qt creates the line edit when a combo becomes editable -- which in
        # this dialog happens after construction -- so hide its caret here
        # too (unless the combo already genuinely has focus).
        self._set_line_edit_cursor_width(1 if self.hasFocus() else 0)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._set_line_edit_cursor_width(1)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._set_line_edit_cursor_width(0)

    def setFocus(self, reason=Qt.FocusReason.OtherFocusReason):
        super().setFocus(reason)
        # A programmatic setFocus() on a hidden (not yet shown) widget does
        # not deliver focusInEvent, so sync the caret state here as well;
        # on a visible widget this simply repeats focusInEvent's update.
        self._set_line_edit_cursor_width(1)

    def clearFocus(self):
        super().clearFocus()
        self._set_line_edit_cursor_width(0)

    def wheelEvent(self, event):
        if not self.view().isVisible():
            event.ignore()
            return
        super().wheelEvent(event)


class SettingsDialog(QDialog):
    settings_saved = pyqtSignal()
    hud_reset_requested = pyqtSignal()
    quit_requested = pyqtSignal()
    mic_level = pyqtSignal(int)  # thread-safe volume meter (audio thread -> GUI)

    HELP_TEXTS = {
        "api_key": (
            "API key",
            "What: Your Google AI Studio API key. Every model call (live, batch, "
            "rewrite, tone, translation) is made with this key.\n"
            "When you need it: Always — paste a key from Google AI Studio, then "
            "Test Connection. Without a valid key nothing can dictate.\n"
            "When you don't: Never optional; there is no mode that works without it.\n"
            "Cost: The key itself is free from Google AI Studio; usage counts "
            "against that project's limits (see API Limits). It is stored in "
            "Windows Credential Manager when available.",
        ),
        "preset": (
            "Setup preset",
            "What: One-click preview/output model pairs (Gemini 3.5 or Gemini "
            "Transcribe 1, in Live, Batch, or Mix).\n"
            "When you need it: For a quick, known-good setup — pick a preset and "
            "both model rows are filled for you.\n"
            "Custom = your manual pair: choosing Custom, or changing/typing a "
            "preview or output model yourself, switches the preset to Custom.\n"
            "When you don't: If your manual preview/output pair is already right, "
            "leave it on Custom.\n"
            "Cost: A preset itself costs nothing; the mode it selects decides the "
            "calls (Mix = 2 API calls per dictation, Live/Batch = 1).",
        ),
        "preview_model": (
            "Preview model",
            "What: The live model that streams and types as you speak — this types "
            "live into the app/preview while you talk.\n"
            "When you need it: Live and Mix modes. In Live its text is final; in "
            "Mix it is the dimmed live preview replaced by the batch final on stop.\n"
            "When you don't: Batch-only setups — set it to (none) and there is no "
            "live typing; recording is transcribed whole when you stop.\n"
            "Cost: 1 live stream per dictation (plus the batch call in Mix).",
        ),
        "output_model": (
            "Output model",
            "What: The batch model that transcribes the whole clip when you stop.\n"
            "When you need it: Batch and Mix modes — it produces the final text.\n"
            "When you don't: In Live-only it is only the rescue/fallback: it is "
            "used only if the live stream returns nothing. Setting both a preview "
            "and an output model is recommended for best final accuracy (Mix).\n"
            "Cost: 1 request per dictation (the second call in Mix).",
        ),
        "native_correction": (
            "Native correction",
            "What: Correction built into the voice/transcribe models themselves — "
            "High and Normal use the native SMART mode (filler/stutter cleanup "
            "and punctuation), Verbatim keeps exact words.\n"
            "When you need it: Always a choice, but it needs no separate service.\n"
            "When you don't: Pick Verbatim when you want exact wording dictated "
            "for quotes/code; SMART vs verbatim is the whole choice.\n"
            "Cost: No extra API call — built into the voice models.",
        ),
        "correction": (
            "Native correction",
            "What: Correction built into the voice/transcribe models themselves — "
            "High and Normal use the native SMART mode (filler/stutter cleanup "
            "and punctuation), Verbatim keeps exact words.\n"
            "When you need it: Always a choice, but it needs no separate service.\n"
            "When you don't: Pick Verbatim for exact wording; SMART vs verbatim "
            "is the whole choice.\n"
            "Cost: No extra API call — built into the voice models.",
        ),
        "rewrite_pass": (
            "Rewrite pass",
            "What: An extra pass over the whole finalized phrase that fixes "
            "language/script issues across the full sentence (wrong-script words, "
            "script mixing in Bangla/English speech).\n"
            "When you need it: When whole-phrase script fixes matter, or with "
            "Batch/Verbatim output that has no native cleanup.\n"
            "When you don't: In Mix with SMART (High/Normal) native correction it "
            "is usually less needed, because the batch final already cleaned the "
            "phrase up.\n"
            "Cost: +1 extra API call and a short delay per dictation.",
        ),
        "rewrite": (
            "Rewrite pass",
            "What: An extra pass over the whole finalized phrase that fixes "
            "language/script issues across the full sentence.\n"
            "When you need it: When whole-phrase script fixes matter.\n"
            "When you don't: In Mix with SMART native correction it is usually "
            "less needed.\n"
            "Cost: +1 extra API call and a short delay per dictation.",
        ),
        "rewrite_model": (
            "Rewrite model",
            "What: The (text/REST) model used for the post-dictation passes — "
            "rewrite, tone changer, and translator.\n"
            "When you need it: Only when Rewrite pass, Tone changer, or "
            "Translator is on. Not needed otherwise — with all three off this "
            "model is never called.\n"
            "When you don't: Leave the default when no post-pass is on; in Mix "
            "it is often unnecessary because the batch final is already clean.\n"
            "Cost: 1 API call per active post-pass (rewrite/tone/translation).",
        ),
        "tone": (
            "Tone changer",
            "What: Rewrites the finished dictation in a chosen tone — Professional, "
            "Humanizer, Casual, or Concise (Off = no tone change).\n"
            "When you need it: Professional is best for professional "
            "messages/conversations (polite, work-ready); Humanizer keeps your "
            "voice natural while removing robotic phrasing.\n"
            "When you don't: Off when you want your words exactly as spoken.\n"
            "Cost: Needs the rewrite model set, plus 1 extra API call per dictation.",
        ),
        "tone_changer": (
            "Tone changer",
            "What: Rewrites the finished dictation in a chosen tone — Professional, "
            "Humanizer, Casual, or Concise.\n"
            "When you need it: Professional for professional messages/conversations; "
            "Humanizer keeps your voice natural.\n"
            "When you don't: Off when you want your words exactly as spoken.\n"
            "Cost: Needs the rewrite model set, plus 1 extra API call per dictation.",
        ),
        "translator": (
            "Translator",
            "What: Translates the meaning of the whole phrase into the selected "
            "language after dictation ends.\n"
            "When you need it: Only with a single-language mode (Bangla Only or "
            "English Only) — it needs the rewrite model + single-language mode.\n"
            "When you don't: Off (default) transcribes in the selected language/"
            "script without changing meaning; mixed modes (Bangla primary/Auto) "
            "skip translation even if this is on.\n"
            "Cost: 1 extra API call with the rewrite model per dictation.",
        ),
        "injection": (
            "Text Injection",
            "What: How finished text reaches the app you are dictating into — "
            "live typing vs block paste.\n"
            "Live typing writes into the app as you speak (natural in chat/doc "
            "boxes, but the caret/apps see keystrokes arrive live).\n"
            "Block paste pastes the finished text once when you stop (safer in "
            "terminals, password fields, and apps that mishandle fast typing).\n"
            "When you don't need live typing: Batch mode has nothing live to type.\n"
            "Cost: No extra API call either way.",
        ),
        "text_injection": (
            "Text Injection",
            "What: How finished text reaches the app — live typing as you speak "
            "vs block paste once when you stop.\n"
            "When you need it: Live typing for a natural feel in normal text "
            "boxes; block paste for terminals/password fields/sensitive apps.\n"
            "Cost: No extra API call either way.",
        ),
        "preview_bubble": (
            "Live preview bubble",
            "What: The floating preview bubble above the bar showing the live "
            "transcript as you speak (in Mix it is dimmed/provisional until the "
            "batch final replaces it).\n"
            "When you need it: To confirm the mic is hearing you and to watch "
            "words arrive in Live/Mix.\n"
            "When you don't: Batch-only has no live text to show; turn it off for "
            "a cleaner screen or screen-sharing.\n"
            "Cost: None — no extra API call.",
        ),
        "preview": (
            "Live preview bubble",
            "What: The floating preview bubble above the bar showing the live "
            "transcript as you speak (dimmed/provisional in Mix).\n"
            "When you need it: To confirm the mic is hearing you in Live/Mix.\n"
            "When you don't: Batch-only, or for a cleaner screen.\n"
            "Cost: None — no extra API call.",
        ),
        "live_preview": (
            "Live preview bubble",
            "What: The floating preview bubble above the bar showing the live "
            "transcript as you speak (dimmed/provisional in Mix).\n"
            "When you need it: To confirm the mic is hearing you in Live/Mix.\n"
            "When you don't: Batch-only, or for a cleaner screen.\n"
            "Cost: None — no extra API call.",
        ),
        "auto_hide": (
            "Auto-hide bar",
            "What: Hides the floating bar except while recording.\n"
            "When you need it: For a cleaner desktop — the bar appears only while "
            "you dictate.\n"
            "When you don't: Leave it off if you like clicking the bar or seeing "
            "its state at all times.\n"
            "Cost: None.",
        ),
        "sound": (
            "Sound",
            "What: Plays a short chime when recording starts and stops.\n"
            "When you need it: When you dictate without looking at the bar, so you "
            "know recording began/ended.\n"
            "When you don't: In quiet rooms, meetings, or recordings — turn it off.\n"
            "Cost: None.",
        ),
        "custom_terms": (
            "Custom terms",
            "What: Names, spellings, and domain vocabulary (comma-separated) "
            "given to the model to bias recognition — e.g. names, Dhaka, PyQt6, "
            "Bangla terms.\n"
            "When you need it: When the same proper nouns/terms keep being "
            "misheard.\n"
            "When you don't: For ordinary speech with no recurring special terms.\n"
            "Cost: No extra API call — it rides along with the transcription prompt.",
        ),
        "custom_vocabulary": (
            "Custom terms",
            "What: Names and domain vocabulary (comma-separated) used to bias "
            "recognition toward your exact spellings.\n"
            "When you need it: When proper nouns/terms keep being misheard.\n"
            "When you don't: For ordinary speech.\n"
            "Cost: No extra API call.",
        ),
        "device": (
            "Microphone device",
            "What: Which audio input device Self-Whisper records from (Default "
            "System Microphone or a specific mic/headset).\n"
            "When you need it: When several mics/headsets are connected and the "
            "default is the wrong one. Use Refresh after plugging a device in, "
            "then Test Mic and speak — the meter should move.\n"
            "When you don't: When the default system microphone is already correct.\n"
            "Cost: None.",
        ),
        "vad": (
            "Auto-stop on silence (VAD)",
            "What: Voice activity detection — ends a toggle dictation "
            "automatically after the chosen silence.\n"
            "When you need it: Hands-free toggle dictation where you want the "
            "app to stop when you stop speaking.\n"
            "When you don't: Push-to-talk stops on key release, so VAD does not "
            "apply there; long thoughtful pauses may be cut off if the silence "
            "window is short.\n"
            "Cost: None.",
        ),
        "shortcuts": (
            "Shortcuts",
            "What: The two global hotkeys — Toggle (press to start/stop) and "
            "Push-to-talk (hold to talk). Both shortcuts are always active at "
            "the same time; there is no mode to pick.\n"
            "When you need it: Click Record, then press the keys you want; Esc "
            "cancels capture. Releasing push-to-talk only stops a session it "
            "started, so it can never cut off a toggle dictation.\n"
            "Reset to Defaults restores ctrl+shift+space (toggle) and f8 "
            "(push-to-talk).\n"
            "Cost: None.",
        ),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        ensure_bengali_font()
        self.setWindowTitle("Self-Whisper Settings")
        self.resize(700, 600)
        self.setMinimumSize(640, 480)
        self.setWindowIcon(QIcon(create_mic_pixmap(32)))
        self.setWindowFlags(
            (self.windowFlags() | Qt.WindowType.FramelessWindowHint)
            & ~Qt.WindowType.WindowContextHelpButtonHint
        )

        # Frameless titlebar state (header drag + edge resize).
        self._dragging = False
        self._drag_offset = QPoint()
        self._drag_start_global = QPoint()
        self._drag_start_top_left = QPoint()
        self._drag_start_pos = QPoint()
        self._resizing = False
        self._resize_edge = ""
        self._resize_start_global = QPoint()
        self._resize_start_pos = QPoint()
        self._resize_start_geometry = QRect()
        self._resize_start_rect = QRect()
        self.header_widget = None
        self.window_close_btn = None

        self._test_audio_engine = None
        self._capture = None
        self._capture_target = None
        self._capture_button = None
        self.mic_level.connect(self._set_meter)
        self._applying_preset = False
        self._init_styling()
        self._init_ui()
        # Frameless interactions: the dialog filter sees presses that
        # propagate up from inert children; header children also get the
        # filter directly so their (inert) press/move events reach the
        # drag logic before the label swallows them. Mouse tracking is
        # enabled everywhere so hover can drive the resize cursors.
        self.setMouseTracking(True)
        self.installEventFilter(self)
        for _child in self.findChildren(QWidget):
            _child.setMouseTracking(True)
        if self.header_widget is not None:
            self.header_widget.installEventFilter(self)
            for _child in self.header_widget.findChildren(QWidget):
                _child.installEventFilter(self)
        self._load_values()
        self._load_logs()

    def _init_styling(self):
        # NOTE: header/footer strip styles use objectName-scoped selectors
        # (see _init_ui). An unscoped stylesheet on a container cascades its
        # border/background onto every child widget (stray underlines,
        # a dark footer gradient washing out the primary Save button).
        sheet = """
            QDialog {
                background-color: #09090b;
                color: #fafafa;
                font-family: 'Inter', 'Segoe UI Variable Text', 'Segoe UI', 'Nirmala UI', Arial, sans-serif;
                border: 1px solid #27272a;
            }
            QTabWidget::pane {
                background-color: transparent;
                border: none;
                padding: 0;
            }
            QTabBar {
                background: transparent;
                border: none;
            }
            QTabBar::tab {
                background-color: transparent;
                color: #a1a1aa;
                border: 1px solid transparent;
                border-radius: 8px;
                min-width: 88px;
                padding: 8px 12px;
                margin-right: 6px;
                font-size: 12px;
                font-weight: 500;
            }
            QTabBar::tab:selected {
                background-color: #1e1e22;
                color: #fafafa;
                border-color: #333338;
                font-weight: 600;
            }
            QTabBar::tab:hover:!selected {
                background-color: #141417;
                color: #e4e4e7;
            }
            QFrame.selfui-card {
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #141417, stop:1 #0d0d10);
                border: 1px solid #27272a;
                border-radius: 10px;
            }
            QLabel {
                color: #e4e4e7;
                font-size: 12px;
                background: transparent;
            }
            QLabel.hint {
                color: #a1a1aa;
                font-size: 11px;
                background: transparent;
            }
            QLineEdit {
                background-color: #09090b;
                border: 1px solid #27272a;
                border-radius: 7px;
                color: #fafafa;
                padding: 7px 11px;
                font-size: 12px;
                font-family: 'Tiro Bangla', 'Segoe UI', 'Nirmala UI', sans-serif;
            }
            QLineEdit:focus {
                border-color: #71717a;
            }
            QComboBox {
                background-color: #09090b;
                border: 1px solid #27272a;
                border-radius: 7px;
                color: #fafafa;
                padding: 7px 12px;
                font-size: 12px;
            }
            QComboBox:focus {
                border-color: #71717a;
            }
            QComboBox QAbstractItemView {
                background-color: #09090b;
                color: #fafafa;
                selection-background-color: #27272a;
                selection-color: #ffffff;
                border: 1px solid #27272a;
                padding: 4px;
                outline: none;
            }
            QRadioButton, QCheckBox {
                color: #e4e4e7;
                font-size: 12px;
                spacing: 8px;
                background: transparent;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #52525b;
                border-radius: 4px;
                background: #101012;
            }
            QCheckBox::indicator:hover {
                border-color: #71717a;
            }
            QCheckBox::indicator:checked {
                background-color: #e4e4e7;
                border-color: #e4e4e7;
                image: url(__CHECK_IMG__);
            }
            QRadioButton::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #52525b;
                border-radius: 8px;
                background: #101012;
            }
            QRadioButton::indicator:hover {
                border-color: #71717a;
            }
            QRadioButton::indicator:checked {
                background-color: #e4e4e7;
                border-color: #e4e4e7;
                image: url(__RADIO_IMG__);
            }
            QPushButton {
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1c1c20, stop:1 #121215);
                border: 1px solid #27272a;
                border-radius: 7px;
                color: #e4e4e7;
                padding: 7px 12px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #27272a, stop:1 #18181b);
                border-color: #3f3f46;
                color: #ffffff;
            }
            QPushButton#PrimaryBtn {
                background-color: #fafafa;
                border: 1px solid #fafafa;
                color: #111113;
                font-weight: 600;
                padding: 7px 20px;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #d4d4d8;
                border-color: #d4d4d8;
                color: #111113;
            }
            QPushButton#PrimaryBtn:pressed {
                background-color: #a1a1aa;
                border-color: #a1a1aa;
                color: #111113;
            }
            QPushButton#ActionBtn {
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #27272a, stop:1 #18181b);
                border: 1px solid #3f3f46;
                color: #fafafa;
                padding: 7px 12px;
                font-weight: 600;
            }
            QPushButton#ActionBtn:hover {
                background-color: #3f3f46;
                border-color: #52525b;
                color: #ffffff;
            }
            QPushButton#DangerBtn {
                background-color: rgba(239, 68, 68, 0.08);
                border: 1px solid rgba(239, 68, 68, 0.35);
                color: #f87171;
                padding: 7px 14px;
                font-weight: 600;
            }
            QPushButton#DangerBtn:hover {
                background-color: #dc2626;
                border-color: #ef4444;
                color: #ffffff;
            }
            QPushButton#HelpBtn {
                background-color: #1c1c20;
                border: 1px solid #3f3f46;
                border-radius: 9px;
                color: #a1a1aa;
                padding: 0px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton#HelpBtn:hover {
                background-color: #27272a;
                border-color: #52525b;
                color: #fafafa;
            }
            QPushButton#WindowCloseBtn {
                background-color: #1c1c20;
                border: 1px solid #333338;
                border-radius: 10px;
                padding: 0px;
            }
            QPushButton#WindowCloseBtn:hover {
                background-color: #dc2626;
                border-color: #dc2626;
            }
            QPushButton#WindowCloseBtn:pressed {
                background-color: #991b1b;
                border-color: #991b1b;
            }
            QProgressBar {
                background-color: #09090b;
                border: 1px solid #27272a;
                border-radius: 5px;
                height: 10px;
                text-align: center;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #a1a1aa, stop:1 #fafafa);
                border-radius: 4px;
            }
            QPlainTextEdit, QListWidget {
                background-color: #050507;
                border: 1px solid #27272a;
                border-radius: 8px;
                color: #d4d4d8;
                font-family: 'JetBrains Mono', 'Cascadia Mono', Consolas, 'Nirmala UI', monospace;
                font-size: 11px;
                padding: 6px;
            }
            QScrollArea {
                background-color: #09090b;
                border: none;
            }
            QScrollArea QScrollBar:vertical {
                background: none;
                width: 8px;
                margin: 2px 0 2px 0;
            }
            QScrollArea QScrollBar::handle:vertical {
                background-color: #27272a;
                border-radius: 4px;
                min-height: 30px;
            }
            QScrollArea QScrollBar::handle:vertical:hover {
                background-color: #52525b;
            }
            QScrollArea QScrollBar::add-line:vertical,
            QScrollArea QScrollBar::sub-line:vertical {
                height: 0;
                background: none;
                border: none;
            }
            QScrollArea QScrollBar::add-page:vertical,
            QScrollArea QScrollBar::sub-page:vertical {
                background: none;
            }
            QLabel:disabled {
                color: #5b5b66;
            }
            QLineEdit:disabled {
                color: #5b5b66;
                background-color: #0c0c0e;
                border-color: #1f1f22;
            }
            QComboBox:disabled {
                color: #5b5b66;
                border-color: #1f1f22;
                background-color: #0c0c0e;
            }
            QPushButton:disabled {
                color: #5b5b66;
                background-color: #101012;
                border-color: #1f1f22;
            }
        """
        sheet = sheet.replace("__CHECK_IMG__", _indicator_image_path("check"))
        sheet = sheet.replace("__RADIO_IMG__", _indicator_image_path("radio"))
        self.setStyleSheet(sheet)

    def _create_card(self, title: str, parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
        card.setProperty("class", "selfui-card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 16)
        card_layout.setSpacing(10)
        header = QLabel(title, card)
        header.setStyleSheet("color: #fafafa; font-size: 12px; font-weight: 600; letter-spacing: 0.2px;")
        card_layout.addWidget(header)
        return card, card_layout

    @staticmethod
    def _row_label(text: str, parent: QWidget) -> QLabel:
        """Field label in the shared fixed-width, right-aligned column."""
        label = QLabel(text, parent)
        label.setFixedWidth(112)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    @staticmethod
    def _compact_combo(combo: QComboBox, min_contents: int = 12) -> QComboBox:
        """Stops a combo's minimum width ballooning to its longest item.

        Without this, long device/model names force the whole tab page wider
        than the dialog (clipped buttons; the scroll area hides overflow).
        """
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(min_contents)
        combo.setMinimumWidth(0)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return combo

    def _help_button(self, key, parent=None) -> QPushButton:
        btn = QPushButton("?", parent if parent is not None else self)
        btn.setObjectName("HelpBtn")
        btn.setFixedSize(18, 18)
        btn.setToolTip("What is this?")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _checked=False, k=key: self._show_help(k))
        return btn

    def _show_help(self, key):
        title, body = self.HELP_TEXTS.get(key, (key, key))
        QMessageBox.information(self, title, body)

    @staticmethod
    def _combo_value(combo) -> str:
        if combo is None:
            return ""
        text = combo.currentText().strip()
        idx = combo.currentIndex()
        if idx >= 0:
            # Editable combos keep a stale index when text is typed or set via
            # setCurrentText: the visible text wins when it diverges from the
            # selected item; otherwise the item data is the effective value.
            try:
                item_text = combo.itemText(idx).strip()
            except Exception:
                item_text = text
            if text and text != item_text:
                return "" if text == "(none)" else text
            data = combo.itemData(idx)
            if data is not None:
                value = str(data).strip()
                return "" if value == "(none)" else value
        return "" if text == "(none)" else text

    @staticmethod
    def _set_model_combo_value(combo, value):
        value = str(value or "").strip()
        for i in range(combo.count()):
            data = combo.itemData(i)
            if data is not None and str(data).strip() == value:
                combo.setCurrentIndex(i)
                return
        for i in range(combo.count()):
            if combo.itemText(i).strip() == value:
                combo.setCurrentIndex(i)
                return
        combo.setCurrentText(value or "(none)")

    def _update_mode_summary(self):
        if not hasattr(self, "mode_summary"):
            return
        if not hasattr(self, "preview_model_combo") or not hasattr(self, "output_model_combo"):
            return
        preview = self._combo_value(self.preview_model_combo)
        output = self._combo_value(self.output_model_combo)
        engine, _live_model, _batch_model = resolve_plan_from_models(preview, output)
        if engine == "mix":
            text = "Mode: Mix — dimmed live preview + batch final on stop (2 API calls per dictation)."
        elif engine == "live":
            text = "Mode: Live — streams as you speak (batch model only rescues if the stream returns nothing)."
        elif engine == "batch":
            text = "Mode: Batch — records first, transcribes the whole clip when you stop (no live typing)."
        else:
            text = "Mode: none — pick a preview model, an output model, or both."
        self.mode_summary.setText(text)

    def _update_rewrite_model_enabled(self, _value=None):
        """Gray out the Rewrite model row when no post-pass needs it.

        Needed only when Rewrite pass is on, Tone changer is not Off, or
        Translator is on. Guards missing widgets because this is connected
        before the Language tab (Translator) is built and may fire while
        _load_values is still applying earlier values.
        """
        if not hasattr(self, "rewrite_model_combo"):
            return
        rewrite_check = getattr(self, "rewrite_check", None)
        rewrite_on = bool(rewrite_check is not None and rewrite_check.isChecked())
        tone_combo = getattr(self, "tone_combo", None)
        tone_data = None
        if tone_combo is not None:
            try:
                tone_data = tone_combo.currentData()
            except Exception:
                tone_data = None
        tone_on = tone_data not in (None, "off")
        translator_check = getattr(self, "translator_check", None)
        translator_on = bool(
            translator_check is not None and translator_check.isChecked()
        )
        needed = rewrite_on or tone_on or translator_on
        self.rewrite_model_combo.setEnabled(needed)
        if hasattr(self, "fetch_models_btn"):
            self.fetch_models_btn.setEnabled(needed)
        if hasattr(self, "rewrite_model_label"):
            self.rewrite_model_label.setEnabled(needed)
        # The Tone changer is a rewrite-model feature: it is only usable
        # while the Rewrite pass (its master switch) is on.
        if tone_combo is not None:
            tone_combo.setEnabled(rewrite_on)
        if hasattr(self, "tone_label"):
            self.tone_label.setEnabled(rewrite_on)

    def _update_vad_silence_enabled(self, _value=None):
        """Gray out the VAD silence combo when Auto-stop on silence is off."""
        if not hasattr(self, "vad_silence_combo"):
            return
        vad_check = getattr(self, "vad_check", None)
        self.vad_silence_combo.setEnabled(
            bool(vad_check is not None and vad_check.isChecked())
        )

    def _update_vad_enabled(self, _value=None):
        self._update_vad_silence_enabled(_value)

    def _on_preset_changed(self, index=None):
        if getattr(self, "_applying_preset", False):
            return
        if not hasattr(self, "preset_combo"):
            return
        preset_id = None
        if index is not None:
            try:
                if 0 <= int(index) < self.preset_combo.count():
                    preset_id = self.preset_combo.itemData(int(index))
            except Exception:
                preset_id = None
        if preset_id is None:
            preset_id = self.preset_combo.currentData()
        if not preset_id or preset_id == "custom":
            self._update_mode_summary()
            return
        preview, output = preset_models(str(preset_id))
        self._applying_preset = True
        try:
            self._set_model_combo_value(self.preview_model_combo, preview)
            self._set_model_combo_value(self.output_model_combo, output)
        finally:
            self._applying_preset = False
        self._update_mode_summary()

    def _on_preview_output_changed(self, text=None):
        if getattr(self, "_applying_preset", False):
            return
        if not hasattr(self, "preset_combo"):
            return
        # Sync a stale editable-combo index when the typed/set text exactly
        # matches an existing item (setCurrentText does not move the index).
        sender = self.sender()
        if sender is not None and text:
            try:
                match_idx = sender.findText(str(text).strip())
                if match_idx >= 0 and match_idx != sender.currentIndex():
                    sender.setCurrentIndex(match_idx)
            except Exception:
                pass
        idx = self.preset_combo.findData("custom")
        if idx != -1 and self.preset_combo.currentIndex() != idx:
            self.preset_combo.setCurrentIndex(idx)
        self._update_mode_summary()

    def _open_selfstudy_site(self):
        QDesktopServices.openUrl(QUrl("https://www.selfstudy.xyz"))

    # ------------------------------------------------- frameless titlebar --
    # Drag (header strip) and edge-resize logic, factored into helpers that
    # take plain global points so they work on a hidden, never-shown dialog
    # (after grab() layout polish) with no event objects involved.
    @staticmethod
    def _coerce_point(pos) -> QPoint:
        if pos is None:
            return QPoint()
        if isinstance(pos, QPoint):
            return QPoint(pos)
        if isinstance(pos, QPointF):
            return pos.toPoint()
        if hasattr(pos, "toPoint"):
            try:
                return pos.toPoint()
            except Exception:
                pass
        if hasattr(pos, "x") and hasattr(pos, "y"):
            try:
                return QPoint(int(pos.x()), int(pos.y()))
            except Exception:
                pass
        try:
            return QPoint(int(pos[0]), int(pos[1]))
        except Exception:
            return QPoint()

    def _event_global_pos(self, event) -> QPoint:
        try:
            gp = event.globalPosition()
            if hasattr(gp, "toPoint"):
                return gp.toPoint()
            return QPoint(int(gp.x()), int(gp.y()))
        except Exception:
            pass
        try:
            return self._coerce_point(event.globalPos())
        except Exception:
            pass
        try:
            return self.mapToGlobal(event.position().toPoint())
        except Exception:
            pass
        try:
            return self.mapToGlobal(event.pos())
        except Exception:
            return QPoint()

    @staticmethod
    def _global_rect(widget) -> QRect:
        # rect() is in the widget's own coords; mapToGlobal() expects that.
        # (geometry() is in parent coords and would double-count the offset.)
        rect = widget.rect()
        top_left = widget.mapToGlobal(rect.topLeft())
        bottom_right = widget.mapToGlobal(rect.bottomRight())
        return QRect(top_left, bottom_right)

    def _header_contains_global(self, global_pos) -> bool:
        header = getattr(self, "header_widget", None)
        if header is None:
            return False
        try:
            return self._global_rect(header).contains(self._coerce_point(global_pos))
        except Exception:
            return False

    def _header_button_widgets(self):
        buttons = []
        for attr in ("site_btn", "window_close_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                buttons.append(btn)
        return buttons

    def _is_header_button_widget(self, watched) -> bool:
        return watched in self._header_button_widgets()

    def _is_over_header_button(self, global_pos) -> bool:
        pos = self._coerce_point(global_pos)
        for btn in self._header_button_widgets():
            try:
                if self._global_rect(btn).contains(pos):
                    return True
            except Exception:
                continue
        return False

    # Alias: same check, alternate natural name.
    def _is_on_header_button(self, global_pos) -> bool:
        return self._is_over_header_button(global_pos)

    def _resize_edge_at(self, global_pos) -> str:
        if self.isMaximized():
            return ""
        pos = self._coerce_point(global_pos)
        rect = self.frameGeometry()
        if rect.isNull() or rect.width() <= 0 or rect.height() <= 0:
            return ""
        margin = 6
        if not rect.adjusted(-margin, -margin, margin, margin).contains(pos):
            return ""
        near_left = abs(pos.x() - rect.left()) <= margin
        near_right = abs(pos.x() - rect.right()) <= margin
        near_top = abs(pos.y() - rect.top()) <= margin
        near_bottom = abs(pos.y() - rect.bottom()) <= margin
        if near_top and near_left:
            return "top-left"
        if near_top and near_right:
            return "top-right"
        if near_bottom and near_left:
            return "bottom-left"
        if near_bottom and near_right:
            return "bottom-right"
        if near_left:
            return "left"
        if near_right:
            return "right"
        if near_top:
            return "top"
        if near_bottom:
            return "bottom"
        return ""

    @staticmethod
    def _cursor_for_edge(edge: str):
        return {
            "": None,
            "left": Qt.CursorShape.SizeHorCursor,
            "right": Qt.CursorShape.SizeHorCursor,
            "top": Qt.CursorShape.SizeVerCursor,
            "bottom": Qt.CursorShape.SizeVerCursor,
            "top-left": Qt.CursorShape.SizeFDiagCursor,
            "bottom-right": Qt.CursorShape.SizeFDiagCursor,
            "top-right": Qt.CursorShape.SizeBDiagCursor,
            "bottom-left": Qt.CursorShape.SizeBDiagCursor,
        }.get(edge)

    def _update_hover_cursor(self, global_pos):
        edge = self._resize_edge_at(global_pos)
        cursor_shape = self._cursor_for_edge(edge)
        try:
            if cursor_shape is None:
                self.unsetCursor()
            else:
                self.setCursor(QCursor(cursor_shape))
        except Exception:
            pass
        return edge

    def _begin_drag(self, global_pos) -> bool:
        pos = self._coerce_point(global_pos)
        if self.isMaximized():
            self._dragging = False
            return False
        if self._is_over_header_button(pos):
            self._dragging = False
            return False
        # Edge/corner presses resize instead of dragging.
        if self._resize_edge_at(pos):
            self._dragging = False
            return False
        if not self._header_contains_global(pos):
            self._dragging = False
            return False
        self._dragging = True
        self._drag_offset = pos - self.frameGeometry().topLeft()
        self._drag_start_global = QPoint(pos)
        self._drag_start_pos = QPoint(pos)
        self._drag_start_top_left = QPoint(self.frameGeometry().topLeft())
        return True

    def _drag_to(self, global_pos) -> bool:
        if not getattr(self, "_dragging", False):
            return False
        pos = self._coerce_point(global_pos)
        self.move(pos - self._drag_offset)
        return True

    def _end_drag(self):
        self._dragging = False
        self._drag_offset = QPoint()

    def _begin_resize(self, global_pos) -> bool:
        pos = self._coerce_point(global_pos)
        if self._is_over_header_button(pos):
            self._resizing = False
            self._resize_edge = ""
            return False
        edge = self._resize_edge_at(pos)
        if not edge:
            self._resizing = False
            self._resize_edge = ""
            return False
        self._resizing = True
        self._resize_edge = edge
        self._resize_start_global = QPoint(pos)
        self._resize_start_pos = QPoint(pos)
        self._resize_start_geometry = QRect(self.frameGeometry())
        self._resize_start_rect = QRect(self.frameGeometry())
        return True

    def _resize_to(self, global_pos) -> bool:
        if not getattr(self, "_resizing", False) or not getattr(self, "_resize_edge", ""):
            return False
        pos = self._coerce_point(global_pos)
        start_rect = QRect(self._resize_start_geometry)
        if start_rect.isNull() or start_rect.width() <= 0:
            start_rect = QRect(self.frameGeometry())
        dx = pos.x() - self._resize_start_global.x()
        dy = pos.y() - self._resize_start_global.y()
        left = start_rect.left()
        top = start_rect.top()
        right = start_rect.right()
        bottom = start_rect.bottom()
        edge = self._resize_edge
        on_left = "left" in edge
        on_right = "right" in edge
        on_top = "top" in edge
        on_bottom = "bottom" in edge
        if on_left:
            left = start_rect.left() + dx
        if on_right:
            right = start_rect.right() + dx
        if on_top:
            top = start_rect.top() + dy
        if on_bottom:
            bottom = start_rect.bottom() + dy
        min_size = self.minimumSize()
        min_w = min_size.width()
        min_h = min_size.height()
        width = right - left + 1
        if min_w > 0 and width < min_w:
            width = min_w
            if on_left and not on_right:
                left = right - width + 1
            else:
                right = left + width - 1
        height = bottom - top + 1
        if min_h > 0 and height < min_h:
            height = min_h
            if on_top and not on_bottom:
                top = bottom - height + 1
            else:
                bottom = top + height - 1
        self.setGeometry(QRect(left, top, right - left + 1, bottom - top + 1))
        return True

    def _end_resize(self):
        self._resizing = False
        self._resize_edge = ""

    def eventFilter(self, watched, event):
        try:
            etype = event.type()
        except Exception:
            return False
        if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            try:
                global_pos = self._event_global_pos(event)
            except Exception:
                return False
            if etype == QEvent.Type.MouseButtonPress:
                try:
                    if event.button() != Qt.MouseButton.LeftButton:
                        return False
                except Exception:
                    return False
                if self._is_header_button_widget(watched) or self._is_over_header_button(global_pos):
                    return False
                # Edge/corner wins over header drag.
                if self._resize_edge_at(global_pos):
                    if self._begin_resize(global_pos):
                        return True
                    return False
                if self._header_contains_global(global_pos):
                    if self._begin_drag(global_pos):
                        return True
                return False
            if etype == QEvent.Type.MouseMove:
                if getattr(self, "_resizing", False):
                    self._resize_to(global_pos)
                    return True
                if getattr(self, "_dragging", False):
                    self._drag_to(global_pos)
                    return True
                try:
                    buttons = event.buttons()
                except Exception:
                    buttons = Qt.MouseButton.NoButton
                if not (buttons & Qt.MouseButton.LeftButton):
                    if self._is_header_button_widget(watched) or self._is_over_header_button(global_pos):
                        return False
                    self._update_hover_cursor(global_pos)
                return False
            # MouseButtonRelease
            if getattr(self, "_resizing", False) or getattr(self, "_dragging", False):
                self._end_resize()
                self._end_drag()
                return True
            return False
        return False

    def mousePressEvent(self, event):
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                global_pos = self._event_global_pos(event)
                if not self._is_over_header_button(global_pos):
                    if self._resize_edge_at(global_pos):
                        if self._begin_resize(global_pos):
                            event.accept()
                            return
                    elif self._header_contains_global(global_pos):
                        if self._begin_drag(global_pos):
                            event.accept()
                            return
        except Exception:
            pass
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        try:
            global_pos = self._event_global_pos(event)
            if getattr(self, "_resizing", False):
                self._resize_to(global_pos)
                event.accept()
                return
            if getattr(self, "_dragging", False):
                self._drag_to(global_pos)
                event.accept()
                return
            try:
                buttons = event.buttons()
            except Exception:
                buttons = Qt.MouseButton.NoButton
            if not (buttons & Qt.MouseButton.LeftButton):
                if not self._is_over_header_button(global_pos):
                    self._update_hover_cursor(global_pos)
        except Exception:
            pass
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, "_resizing", False) or getattr(self, "_dragging", False):
            self._end_resize()
            self._end_drag()
            try:
                event.accept()
                return
            except Exception:
                pass
        super().mouseReleaseEvent(event)

    # ------------------------------------------------------------------ UI --
    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header (objectName-scoped so the strip style cannot cascade its
        # border/background onto child labels and buttons)
        header_widget = QWidget(self)
        self.header_widget = header_widget
        header_widget.setObjectName("SettingsHeader")
        header_widget.setStyleSheet(
            "QWidget#SettingsHeader {"
            " background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #141417, stop:1 #09090b);"
            " border-bottom: 1px solid #27272a;"
            " }"
        )
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(18, 12, 18, 12)

        brand_icon = QLabel(header_widget)
        brand_icon.setPixmap(create_mic_pixmap(30))
        header_layout.addWidget(brand_icon)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_label = QLabel("Self-Whisper", header_widget)
        title_label.setStyleSheet("font-size: 15px; font-weight: 700; color: #fafafa;")
        title_box.addWidget(title_label)
        sub_label = QLabel("Real-time Gemini Live speech-to-text for Windows", header_widget)
        sub_label.setProperty("class", "hint")
        title_box.addWidget(sub_label)
        header_layout.addLayout(title_box)
        header_layout.addStretch(1)

        self.site_btn = QPushButton("selfstudy.xyz", header_widget)
        self.site_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.site_btn.setToolTip("Visit Self Study (https://www.selfstudy.xyz)")
        self.site_btn.clicked.connect(self._open_selfstudy_site)
        header_layout.addWidget(self.site_btn)

        self.window_close_btn = QPushButton("", header_widget)
        self.window_close_btn.setObjectName("WindowCloseBtn")
        self.window_close_btn.setFixedSize(30, 30)
        self.window_close_btn.setIcon(QIcon(create_close_pixmap(30)))
        self.window_close_btn.setIconSize(QSize(30, 30))
        self.window_close_btn.setToolTip("Close")
        self.window_close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.window_close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.window_close_btn.clicked.connect(self.close)
        header_layout.addWidget(self.window_close_btn)
        self.close_btn = self.window_close_btn
        main_layout.addWidget(header_widget)

        # Tabs (pages scroll internally; header + footer stay fixed)
        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        tab_wrap = QWidget(self)
        tab_wrap_layout = QVBoxLayout(tab_wrap)
        tab_wrap_layout.setContentsMargins(12, 8, 12, 8)
        tab_wrap_layout.addWidget(self.tabs)
        main_layout.addWidget(tab_wrap, 1)

        self._build_connection_tab()
        self._build_language_tab()
        self._build_mic_tab()
        self._build_shortcuts_tab()
        self._build_logs_tab()
        self._wrap_tabs_scrollable()

        # Footer (scoped like the header — see _init_styling note)
        footer_widget = QWidget(self)
        footer_widget.setObjectName("SettingsFooter")
        footer_widget.setStyleSheet(
            "QWidget#SettingsFooter {"
            " background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0d0d10, stop:1 #09090b);"
            " border-top: 1px solid #27272a;"
            " }"
        )
        footer_layout = QHBoxLayout(footer_widget)
        footer_layout.setContentsMargins(18, 10, 18, 10)
        self.quit_btn = QPushButton("Quit App", footer_widget)
        self.quit_btn.setObjectName("DangerBtn")
        self.quit_btn.setToolTip("Close Self-Whisper completely")
        self.quit_btn.clicked.connect(self._confirm_quit)
        footer_layout.addWidget(self.quit_btn)
        try:
            from self_whisper.core.version import __version__ as _app_version
        except Exception:
            _app_version = ""
        if _app_version:
            ver_label = QLabel(f"v{_app_version}", footer_widget)
            ver_label.setProperty("class", "hint")
            footer_layout.addWidget(ver_label)
        footer_layout.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", footer_widget)
        self.cancel_btn.clicked.connect(self._on_cancel)
        footer_layout.addWidget(self.cancel_btn)
        self.save_btn = QPushButton("Save Settings", footer_widget)
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._save_values)
        footer_layout.addWidget(self.save_btn)
        main_layout.addWidget(footer_widget)

    def _wrap_tabs_scrollable(self):
        """Puts each tab page inside a scroll area.

        Card content can exceed the dialog height (e.g. Language & Voice on
        small screens). Only the page scrolls — the header and the footer
        (Quit / Cancel / Save Settings) stay fixed and always reachable.
        """
        # Snapshot first: setWidget() reparents the page, which auto-removes
        # its tab and shifts indices — so detach everything up front.
        bg = QColor("#09090b")
        pages = [(self.tabs.widget(i), self.tabs.tabText(i)) for i in range(self.tabs.count())]
        while self.tabs.count():
            self.tabs.removeTab(0)
        for page, label in pages:
            pal = page.palette()
            pal.setColor(QPalette.ColorRole.Window, bg)
            page.setPalette(pal)
            page.setAutoFillBackground(True)
            scroll = QScrollArea(self.tabs)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            spal = scroll.palette()
            spal.setColor(QPalette.ColorRole.Window, bg)
            scroll.setPalette(spal)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, label)
        self.tabs.setCurrentIndex(0)

    def _build_connection_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        card, cl = self._create_card("Google AI Studio API", tab)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.api_key_input = QLineEdit(tab)
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("Paste Google AI Studio API Key (AIzaSy...)")
        key_row.addWidget(self.api_key_input, 1)
        self.show_key_btn = QPushButton("Show", tab)
        self.show_key_btn.setFixedWidth(60)
        self.show_key_btn.setToolTip("Show / Hide API Key")
        self.show_key_btn.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self.show_key_btn)
        key_row.addWidget(self._help_button("api_key", tab))
        cl.addLayout(key_row)

        self.key_storage_hint = QLabel("", tab)
        self.key_storage_hint.setProperty("class", "hint")
        cl.addWidget(self.key_storage_hint)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        preset_row.addWidget(self._row_label("Setup preset:", tab))
        self.preset_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.preset_combo.setObjectName("preset_combo")
        for _preset_id, _label, _preview, _output in MODEL_PRESETS:
            self.preset_combo.addItem(_label, _preset_id)
        self.preset_combo.addItem("Custom", "custom")
        self.preset_combo.setToolTip(
            "One-click preview/output model pairs. Changing a model below "
            "switches this to Custom."
        )
        preset_row.addWidget(self.preset_combo, 1)
        preset_row.addWidget(self._help_button("preset", tab))
        self.test_btn = QPushButton("Test Connection", tab)
        self.test_btn.setObjectName("ActionBtn")
        self.test_btn.setFixedWidth(132)
        self.test_btn.clicked.connect(self._test_api_key)
        preset_row.addWidget(self.test_btn)
        cl.addLayout(preset_row)

        preview_row = QHBoxLayout()
        preview_row.setSpacing(8)
        preview_row.addWidget(self._row_label("Preview model:", tab))
        self.preview_model_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.preview_model_combo.setObjectName("preview_model_combo")
        self.preview_model_combo.setEditable(True)
        self.preview_model_combo.addItem("(none)", "")
        for _name in [
            "gemini-transcribe-live-1",
            "gemini-3.5-transcribe-live",
            "gemini-2.0-flash",
        ]:
            self.preview_model_combo.addItem(_name, _name)
        self.preview_model_combo.setToolTip(
            "Live preview model: streams and types as you speak. Needed for "
            "Live/Mix; set to (none) for Batch-only."
        )
        preview_row.addWidget(self.preview_model_combo, 1)
        preview_row.addWidget(self._help_button("preview_model", tab))
        _preview_spacer = QWidget(tab)
        _preview_spacer.setFixedWidth(112)
        preview_row.addWidget(_preview_spacer)
        cl.addLayout(preview_row)

        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        output_row.addWidget(self._row_label("Output model:", tab))
        self.output_model_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.output_model_combo.setObjectName("output_model_combo")
        self.output_model_combo.setEditable(True)
        self.output_model_combo.addItem("(none)", "")
        for _name in [
            "gemini-transcribe-1",
            "gemini-3.5-transcribe",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
        ]:
            self.output_model_combo.addItem(_name, _name)
        self.output_model_combo.setToolTip(
            "Batch/output model: transcribes the whole clip when you stop. "
            "Needed for Batch/Mix; in Live-only it rescues an empty stream."
        )
        output_row.addWidget(self.output_model_combo, 1)
        output_row.addWidget(self._help_button("output_model", tab))
        _output_spacer = QWidget(tab)
        _output_spacer.setFixedWidth(112)
        output_row.addWidget(_output_spacer)
        cl.addLayout(output_row)

        self.mode_summary = QLabel("", tab)
        self.mode_summary.setObjectName("mode_summary")
        self.mode_summary.setProperty("class", "hint")
        self.mode_summary.setWordWrap(True)
        cl.addWidget(self.mode_summary)

        native_row = QHBoxLayout()
        native_row.setSpacing(8)
        native_row.addWidget(self._row_label("Native correction:", tab))
        self.correct_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.correct_combo.addItem("High: fix grammar, stutters, punctuate", "high")
        self.correct_combo.addItem("Normal: punctuation only", "normal")
        self.correct_combo.addItem("Verbatim: exact words", "verbatim")
        native_row.addWidget(self.correct_combo, 1)
        native_row.addWidget(self._help_button("native_correction", tab))
        cl.addLayout(native_row)

        rewrite_pass_row = QHBoxLayout()
        rewrite_pass_row.setSpacing(8)
        rewrite_pass_row.addWidget(self._row_label("Rewrite pass:", tab))
        self.rewrite_check = QCheckBox("Rewrite full phrase after dictation ends", tab)
        self.rewrite_check.setToolTip(
            "Runs a second AI pass over the whole finalized phrase to fix "
            "language/dual-language (script) issues. Adds a short delay and "
            "one extra API call per dictation."
        )
        rewrite_pass_row.addWidget(self.rewrite_check)
        rewrite_pass_row.addWidget(self._help_button("rewrite_pass", tab))
        rewrite_pass_row.addStretch(1)
        cl.addLayout(rewrite_pass_row)

        rewrite_model_row = QHBoxLayout()
        rewrite_model_row.setSpacing(8)
        self.rewrite_model_label = self._row_label("Rewrite model:", tab)
        rewrite_model_row.addWidget(self.rewrite_model_label)
        self.rewrite_model_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.rewrite_model_combo.setEditable(True)
        self.rewrite_model_combo.addItems([
            "gemini-3.5-flash-lite",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
            "gemini-1.5-flash",
        ])
        self.rewrite_model_combo.setToolTip("REST model used for the rewrite pass.")
        rewrite_model_row.addWidget(self.rewrite_model_combo, 1)
        self.fetch_models_btn = QPushButton("Fetch Models", tab)
        self.fetch_models_btn.setFixedWidth(132)
        self.fetch_models_btn.setToolTip(
            "List models from your API key and refresh both model dropdowns."
        )
        self.fetch_models_btn.clicked.connect(self._fetch_rewrite_models)
        rewrite_model_row.addWidget(self.fetch_models_btn)
        rewrite_model_row.addWidget(self._help_button("rewrite_model", tab))
        cl.addLayout(rewrite_model_row)

        tone_row = QHBoxLayout()
        tone_row.setSpacing(8)
        self.tone_label = self._row_label("Tone changer:", tab)
        tone_row.addWidget(self.tone_label)
        self.tone_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.tone_combo.setObjectName("tone_combo")
        self.tone_combo.addItem("Off", "off")
        self.tone_combo.addItem("Professional", "professional")
        self.tone_combo.addItem("Humanizer", "humanizer")
        self.tone_combo.addItem("Casual", "casual")
        self.tone_combo.addItem("Concise", "concise")
        self.tone_combo.setToolTip(
            "Rewrite the finished dictation in this tone (uses the rewrite model, "
            "one extra call). Off = no tone change."
        )
        tone_row.addWidget(self.tone_combo, 1)
        tone_row.addWidget(self._help_button("tone", tab))
        cl.addLayout(tone_row)

        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.preset_combo.activated.connect(self._on_preset_changed)
        self.preview_model_combo.currentTextChanged.connect(self._on_preview_output_changed)
        self.output_model_combo.currentTextChanged.connect(self._on_preview_output_changed)
        self.rewrite_check.toggled.connect(self._update_rewrite_model_enabled)
        self.tone_combo.currentIndexChanged.connect(self._update_rewrite_model_enabled)
        layout.addWidget(card)

        hint = QLabel("Get a free key from Google AI Studio, paste it above, then Test Connection.", tab)
        hint.setProperty("class", "hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        limits_card, limits_cl = self._create_card("API Limits", tab)
        self.limits_note = QLabel(
            "Transcribe Live 1 (live streaming): generous free-tier allowance, "
            "enough for a single user; sessions last up to 10 minutes.\n"
            "Transcribe 1 (batch/fallback): free on the AI Studio tier, one request "
            "per dictation (the final step in Mix mode — Mix therefore costs a stream + one request).\n"
            "Flash Lite (rewrite/translate): 500 requests/day, 15/min, 250K tokens/min — "
            "pretty solid for a single user.\n"
            "Exact per-model RPM/TPM for your project: Google AI Studio → rate-limit view.\n"
            "Privacy note: on the free Google AI Studio tier, Google may review or use "
            "submitted audio/text to improve its products.",
            tab,
        )
        self.limits_note.setObjectName("limits_note")
        self.limits_note.setProperty("class", "hint")
        self.limits_note.setWordWrap(True)
        limits_cl.addWidget(self.limits_note)
        layout.addWidget(limits_card)

        sys_card, sys_cl = self._create_card("Windows Integration", tab)
        self.startup_check = QCheckBox("Launch Self-Whisper automatically when Windows starts", tab)
        self.startup_check.setToolTip(
            "Registers Self-Whisper in your user startup items (no admin rights required)."
        )
        sys_cl.addWidget(self.startup_check)
        layout.addWidget(sys_card)

        layout.addStretch(1)
        self.tabs.addTab(tab, "Connection")

    def _build_language_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        card, cl = self._create_card("Language & Transcription", tab)
        form = QFormLayout()
        form.setSpacing(10)
        form.setHorizontalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.sound_check = QCheckBox("Play chime on recording start/stop", tab)
        _sound_cell = QWidget(tab)
        _sound_layout = QHBoxLayout(_sound_cell)
        _sound_layout.setContentsMargins(0, 0, 0, 0)
        _sound_layout.setSpacing(8)
        _sound_layout.addWidget(self.sound_check)
        _sound_layout.addWidget(self._help_button("sound", tab))
        _sound_layout.addStretch(1)
        form.addRow("Sound:", _sound_cell)

        self.vocab_input = QLineEdit(tab)
        self.vocab_input.setPlaceholderText("e.g. Self Study, Dhaka, PyQt6, নাম, প্রজেক্ট (comma-separated)")
        self.vocab_input.setToolTip(
            "Custom names, technical terms, or domain vocabulary to guide accurate spelling."
        )
        _vocab_cell = QWidget(tab)
        _vocab_layout = QHBoxLayout(_vocab_cell)
        _vocab_layout.setContentsMargins(0, 0, 0, 0)
        _vocab_layout.setSpacing(8)
        _vocab_layout.addWidget(self.vocab_input, 1)
        _vocab_layout.addWidget(self._help_button("custom_terms", tab))
        form.addRow("Custom terms:", _vocab_cell)
        cl.addLayout(form)
        layout.addWidget(card)

        cardT, clT = self._create_card("Translator", tab)
        # Row layout (not a one-row form) so the checkbox lines up with the
        # label column used by the other rows.
        tform = QHBoxLayout()
        tform.setSpacing(8)
        tform.addWidget(self._row_label("Translate:", tab))

        self.translator_check = QCheckBox("Use Rewrite model also for translation", tab)
        self.translator_check.setToolTip(
            "Off: dictation is transcribed explicitly in the selected language "
            "(e.g. English words written in Bengali script when Bangla is picked) "
            "— no meaning change.\n"
            "On: the Rewrite model also translates the whole phrase's meaning into "
            "the selected language. Only works for specific single languages: "
            "Bangla Only or English Only. Mixed modes skip translation."
        )
        self.translator_check.toggled.connect(self._update_rewrite_model_enabled)
        tform.addWidget(self.translator_check)
        tform.addWidget(self._help_button("translator", tab))
        tform.addStretch(1)
        clT.addLayout(tform)
        layout.addWidget(cardT)

        card2, cl2 = self._create_card("Text Injection", tab)
        _injection_help_row = QHBoxLayout()
        _injection_help_row.addStretch(1)
        _injection_help_row.addWidget(self._help_button("injection", tab))
        cl2.addLayout(_injection_help_row)
        self.typewriter_radio = QRadioButton("Live typing (writes into the app as you speak)", tab)
        self.smart_paste_radio = QRadioButton("Block paste (paste once when you stop)", tab)
        self.inject_btn_group = QButtonGroup(tab)
        self.inject_btn_group.addButton(self.typewriter_radio, 1)
        self.inject_btn_group.addButton(self.smart_paste_radio, 2)
        cl2.addWidget(self.typewriter_radio)
        cl2.addWidget(self.smart_paste_radio)
        layout.addWidget(card2)

        card3, cl3 = self._create_card("Floating Bar", tab)
        self.auto_hide_check = QCheckBox("Auto-hide bar (show only while recording)", tab)
        _auto_hide_row = QHBoxLayout()
        _auto_hide_row.setSpacing(8)
        _auto_hide_row.addWidget(self.auto_hide_check)
        _auto_hide_row.addWidget(self._help_button("auto_hide", tab))
        _auto_hide_row.addStretch(1)
        cl3.addLayout(_auto_hide_row)
        self.preview_check = QCheckBox("Show live transcript preview bubble above floating bar", tab)
        self.preview_check.setToolTip(
            "Displays a floating caption bubble above the bar as you speak."
        )
        _preview_row = QHBoxLayout()
        _preview_row.setSpacing(8)
        _preview_row.addWidget(self.preview_check)
        _preview_row.addWidget(self._help_button("preview_bubble", tab))
        _preview_row.addStretch(1)
        cl3.addLayout(_preview_row)
        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel("Bar lives in the bottom-right corner.", tab), 1)
        self.reset_hud_btn = QPushButton("Reset Position", tab)
        self.reset_hud_btn.clicked.connect(self._reset_hud_position)
        pos_row.addWidget(self.reset_hud_btn)
        cl3.addLayout(pos_row)
        layout.addWidget(card3)
        layout.addStretch(1)
        # "&&" renders a literal & — a bare & is Qt's mnemonic marker and was
        # swallowed (tab read "Language Voice" with an underlined V).
        self.tabs.addTab(tab, "Language && Voice")

    def _build_mic_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        card, cl = self._create_card("Microphone & Audio Input", tab)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(8)
        dev_row.addWidget(self._row_label("Device:", tab))
        self.device_combo = self._compact_combo(_NoWheelComboBox(tab))
        self.device_combo.addItem("Default System Microphone", -1)
        for idx, name in list_input_devices():
            self.device_combo.addItem(f"[{idx}] {name}", idx)
        dev_row.addWidget(self.device_combo, 1)
        self.refresh_mic_btn = QPushButton("Refresh", tab)
        self.refresh_mic_btn.setFixedWidth(92)
        self.refresh_mic_btn.setToolTip("Re-scan connected audio input devices")
        self.refresh_mic_btn.clicked.connect(self._refresh_mic_devices)
        dev_row.addWidget(self.refresh_mic_btn)
        self.test_mic_btn = QPushButton("Test Mic", tab)
        self.test_mic_btn.setObjectName("ActionBtn")
        self.test_mic_btn.setFixedWidth(100)
        self.test_mic_btn.clicked.connect(self._toggle_mic_test)
        dev_row.addWidget(self.test_mic_btn)
        dev_row.addWidget(self._help_button("device", tab))
        cl.addLayout(dev_row)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(8)
        meter_row.addWidget(self._row_label("Volume:", tab))
        self.volume_bar = QProgressBar(tab)
        self.volume_bar.setFixedHeight(14)
        self.volume_bar.setRange(0, 100)
        self.volume_bar.setValue(0)
        self.volume_bar.setTextVisible(False)
        meter_row.addWidget(self.volume_bar, 1)
        self.volume_label = QLabel("0%", tab)
        self.volume_label.setFixedWidth(38)
        meter_row.addWidget(self.volume_label)
        cl.addLayout(meter_row)

        vad_row = QHBoxLayout()
        vad_row.setSpacing(8)
        # Indent to the label column so the row lines up with Device/Volume.
        vad_indent = QWidget(tab)
        vad_indent.setFixedWidth(112)
        vad_row.addWidget(vad_indent)
        self.vad_check = QCheckBox("Auto-stop on silence", tab)
        self.vad_check.setToolTip(
            "End dictation automatically after you go silent "
            "(only for toggle mode; push-to-talk stops on key release).")
        vad_row.addWidget(self.vad_check)
        vad_row.addWidget(QLabel("Silence:", tab))
        self.vad_silence_combo = self._compact_combo(_NoWheelComboBox(tab), min_contents=6)
        self.vad_silence_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.vad_silence_combo.addItem("1.0 s", 1000)
        self.vad_silence_combo.addItem("1.5 s", 1500)
        self.vad_silence_combo.addItem("1.8 s", 1800)
        self.vad_silence_combo.addItem("2.5 s", 2500)
        self.vad_silence_combo.addItem("3.5 s", 3500)
        self.vad_silence_combo.setToolTip("How long silence ends the dictation.")
        self.vad_check.toggled.connect(self._update_vad_silence_enabled)
        vad_row.addWidget(self.vad_silence_combo)
        vad_row.addWidget(self._help_button("vad", tab))
        vad_row.addStretch(1)
        cl.addLayout(vad_row)

        hint = QLabel("Press Test Mic and speak — the bar should move with your voice. Press Stop Test when done.", tab)
        hint.setProperty("class", "hint")
        hint.setWordWrap(True)
        cl.addWidget(hint)
        layout.addWidget(card)
        layout.addStretch(1)
        self.tabs.addTab(tab, "Microphone")

    def _build_shortcuts_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        card, cl = self._create_card("Global Shortcuts (both always active)", tab)

        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(8)
        toggle_row.addWidget(QLabel("Toggle (press to start/stop):", tab), 1)
        self.toggle_key_input = QLineEdit(tab)
        self.toggle_key_input.setPlaceholderText("ctrl+shift+space")
        self.toggle_key_input.setFixedWidth(216)
        toggle_row.addWidget(self.toggle_key_input)
        self.toggle_record_btn = QPushButton("Record", tab)
        self.toggle_record_btn.setObjectName("ActionBtn")
        self.toggle_record_btn.setFixedWidth(92)
        self.toggle_record_btn.clicked.connect(
            lambda: self._start_key_capture(self.toggle_key_input, self.toggle_record_btn))
        toggle_row.addWidget(self.toggle_record_btn)
        cl.addLayout(toggle_row)

        ptt_row = QHBoxLayout()
        ptt_row.setSpacing(8)
        ptt_row.addWidget(QLabel("Push-to-talk (hold to talk):", tab), 1)
        self.ptt_key_input = QLineEdit(tab)
        self.ptt_key_input.setPlaceholderText("f8")
        self.ptt_key_input.setFixedWidth(216)
        ptt_row.addWidget(self.ptt_key_input)
        self.ptt_record_btn = QPushButton("Record", tab)
        self.ptt_record_btn.setObjectName("ActionBtn")
        self.ptt_record_btn.setFixedWidth(92)
        self.ptt_record_btn.clicked.connect(
            lambda: self._start_key_capture(self.ptt_key_input, self.ptt_record_btn))
        ptt_row.addWidget(self.ptt_record_btn)
        cl.addLayout(ptt_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(self._help_button("shortcuts", tab))
        self.hotkey_defaults_btn = QPushButton("Reset to Defaults", tab)
        self.hotkey_defaults_btn.clicked.connect(self._reset_hotkey_defaults)
        btn_row.addWidget(self.hotkey_defaults_btn)
        cl.addLayout(btn_row)

        info = QLabel(
            "Both shortcuts work at the same time — no mode to pick. "
            "Click Record, then press the keys; Esc cancels. "
            "Releasing push-to-talk only stops a session it started, "
            "so it can never cut off a toggle dictation.", tab)
        info.setProperty("class", "hint")
        info.setWordWrap(True)
        cl.addWidget(info)
        layout.addWidget(card)
        layout.addStretch(1)
        self.tabs.addTab(tab, "Shortcuts")

    # ------------------------------------------------- hotkey recording ----
    def _start_key_capture(self, target: QLineEdit, button: QPushButton):
        from self_whisper.input.hotkey_recorder import HotkeyCapture
        self._stop_key_capture(silent=True)
        self._capture_target = target
        self._capture_button = button
        self._capture = HotkeyCapture()
        try:
            self._capture.captured.connect(self._on_key_captured)
            self._capture.cancelled.connect(self._on_key_capture_cancelled)
        except Exception:
            pass
        button.setText("Press keys...")
        button.setEnabled(False)  # re-enabled when capture ends
        target.setPlaceholderText("Press keys now (Esc cancels)...")
        self._capture.start()
        # If the listener failed to start, restore immediately.
        try:
            if not self._capture.is_active:
                self._on_key_capture_cancelled()
        except Exception:
            pass

    def _on_key_captured(self, text: str):
        try:
            if self._capture_target is not None and text:
                self._capture_target.setText(text)
        finally:
            self._end_key_capture()

    def _on_key_capture_cancelled(self):
        self._end_key_capture()

    def _end_key_capture(self):
        try:
            if self._capture_button is not None:
                self._capture_button.setText("Record")
                self._capture_button.setEnabled(True)
        except Exception:
            pass
        try:
            if self.toggle_key_input is not None:
                self.toggle_key_input.setPlaceholderText("ctrl+shift+space")
            if self.ptt_key_input is not None:
                self.ptt_key_input.setPlaceholderText("f8")
        except Exception:
            pass
        self._capture_target = None
        self._capture_button = None

    def _stop_key_capture(self, silent: bool = True):
        cap = getattr(self, "_capture", None)
        if cap is not None:
            try:
                cap.stop(silent=silent)
            except Exception:
                pass
            self._capture = None

    def _reset_hotkey_defaults(self):
        self._stop_key_capture(silent=True)
        self._end_key_capture()
        self.toggle_key_input.setText("ctrl+shift+space")
        self.ptt_key_input.setText("f8")

    def _build_logs_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        hist_card, hist_cl = self._create_card(
            "Dictation History (double-click an item to copy)", tab)
        hist_row = QHBoxLayout()
        hist_row.setSpacing(8)
        hist_row.addStretch(1)
        self.hist_search_input = QLineEdit(tab)
        self.hist_search_input.setPlaceholderText("Filter history...")
        self.hist_search_input.setMaximumWidth(180)
        self.hist_search_input.textChanged.connect(self._filter_history)
        hist_row.addWidget(self.hist_search_input)
        self.copy_hist_btn = QPushButton("Copy", tab)
        self.copy_hist_btn.setFixedWidth(92)
        self.copy_hist_btn.clicked.connect(self._copy_history)
        hist_row.addWidget(self.copy_hist_btn)
        hist_cl.addLayout(hist_row)

        self.history_list = QListWidget(tab)
        self.history_list.setMinimumHeight(120)
        self.history_list.itemDoubleClicked.connect(self._copy_history_item)
        hist_cl.addWidget(self.history_list, 1)
        layout.addWidget(hist_card, 1)

        log_card, log_cl = self._create_card("Application Log", tab)
        log_row = QHBoxLayout()
        log_row.setSpacing(8)
        log_row.addStretch(1)
        self.copy_log_btn = QPushButton("Copy All", tab)
        self.copy_log_btn.setFixedWidth(92)
        self.copy_log_btn.clicked.connect(self._copy_all)
        log_row.addWidget(self.copy_log_btn)
        self.clear_log_btn = QPushButton("Clear", tab)
        self.clear_log_btn.setFixedWidth(92)
        self.clear_log_btn.clicked.connect(self._clear_logs)
        log_row.addWidget(self.clear_log_btn)
        log_cl.addLayout(log_row)

        self.log_view = QPlainTextEdit(tab)
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        log_cl.addWidget(self.log_view, 1)
        layout.addWidget(log_card, 1)

        self.tabs.addTab(tab, "Logs")

    # ---------------------------------------------------------------- logs --
    def _load_logs(self):
        try:
            from self_whisper.core.log_store import get_app_lines, get_dictations, log_hub
            for ts, text in get_dictations():
                self.history_list.addItem(f"[{ts}] {text}")
            self.history_list.scrollToBottom()
            self.log_view.setPlainText("\n".join(get_app_lines()))
            self.log_view.verticalScrollBar().setValue(
                self.log_view.verticalScrollBar().maximum())
            if log_hub is not None:
                try:
                    log_hub.new_entry.disconnect(self._on_log_entry)
                except Exception:
                    pass
                log_hub.new_entry.connect(self._on_log_entry)
        except Exception:
            pass

    def _on_log_entry(self, kind: str, line: str):
        try:
            if kind == "clear":
                self.history_list.clear()
                self.log_view.clear()
                return
            if kind == "dictation":
                self.history_list.addItem(line)
                q = self.hist_search_input.text().strip().lower() if hasattr(self, "hist_search_input") else ""
                if q and q not in line.lower():
                    self.history_list.item(self.history_list.count() - 1).setHidden(True)
                self.history_list.scrollToBottom()
            elif line:
                self.log_view.appendPlainText(line)
        except Exception:
            pass

    def _filter_history(self, query: str):
        try:
            q = (query or "").strip().lower()
            for i in range(self.history_list.count()):
                item = self.history_list.item(i)
                if item is not None:
                    item.setHidden(bool(q and q not in item.text().lower()))
        except Exception:
            pass

    def _copy_history_item(self, item):
        try:
            if item is None:
                return
            raw = item.text()
            # Strip leading "[YYYY-MM-DD HH:MM:SS] " timestamp prefix when copying single entry
            if raw.startswith("[") and "] " in raw:
                raw = raw.split("] ", 1)[1]
            QApplication.clipboard().setText(raw)
        except Exception:
            pass

    def _copy_history(self):
        try:
            from self_whisper.core.log_store import get_dictations
            text = "\n".join(f"[{ts}] {t}" for ts, t in get_dictations())
            QApplication.clipboard().setText(text)
        except Exception:
            pass

    def _copy_all(self):
        try:
            from self_whisper.core.log_store import get_logs_text
            QApplication.clipboard().setText(get_logs_text())
        except Exception:
            pass

    def _clear_logs(self):
        try:
            from self_whisper.core.log_store import clear_all
            clear_all()
        except Exception:
            self.history_list.clear()
            self.log_view.clear()

    # --------------------------------------------------------------- mic ----
    def _reset_hud_position(self):
        config.set("hud_x", None, auto_save=False)
        config.set("hud_y", None, auto_save=True)
        self.hud_reset_requested.emit()
        QMessageBox.information(self, "Bar Position Reset", "The floating bar was reset to the bottom-right corner.")

    def _refresh_mic_devices(self):
        """Re-enumerates audio input devices while preserving current selection."""
        try:
            prev_data = self.device_combo.currentData()
            self.device_combo.blockSignals(True)
            self.device_combo.clear()
            self.device_combo.addItem("Default System Microphone", -1)
            for idx, name in list_input_devices():
                self.device_combo.addItem(f"[{idx}] {name}", idx)
            self.device_combo.blockSignals(False)
            for i in range(self.device_combo.count()):
                if self.device_combo.itemData(i) == prev_data:
                    self.device_combo.setCurrentIndex(i)
                    break
        except Exception:
            pass

    def _toggle_mic_test(self):
        """Starts or stops the real-time microphone test meter."""
        if self._test_audio_engine and self._test_audio_engine.is_recording:
            self._stop_mic_test()
            self.test_mic_btn.setText("Test Mic")
            self._set_meter(0)
        else:
            dev_idx = self.device_combo.currentData()
            if dev_idx == -1:
                dev_idx = None
            self._test_audio_engine = AudioCaptureEngine(
                device_index=dev_idx,
                # Runs on the audio thread -> must only emit the signal.
                level_callback=lambda lv: self.mic_level.emit(int(lv * 100)),
            )
            started = self._test_audio_engine.start()
            if started:
                self.test_mic_btn.setText("Stop Test")
            else:
                self._test_audio_engine = None
                QMessageBox.warning(self, "Mic Error", "Could not open the selected microphone. Try another device.")

    def _set_meter(self, percent: int):
        """GUI-thread slot: actually moves the volume bar."""
        try:
            percent = max(0, min(100, int(percent)))
        except Exception:
            percent = 0
        try:
            if self.volume_bar is not None:
                self.volume_bar.setValue(percent)
            if self.volume_label is not None:
                self.volume_label.setText(f"{percent}%")
        except Exception:
            pass

    def _stop_mic_test(self):
        if self._test_audio_engine:
            try:
                self._test_audio_engine.stop()
            except Exception:
                pass
            self._test_audio_engine = None

    def _on_cancel(self):
        self._stop_key_capture(silent=True)
        self._stop_mic_test()
        self.reject()

    def _confirm_quit(self):
        answer = QMessageBox.question(
            self,
            "Quit Self-Whisper?",
            "Close Self-Whisper completely?\nDictation hotkeys will stop working until you start it again.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._stop_key_capture(silent=True)
            self._stop_mic_test()
            self.quit_requested.emit()
            self.reject()

    def closeEvent(self, event):
        self._stop_key_capture(silent=True)
        self._stop_mic_test()
        super().closeEvent(event)

    def _toggle_key_visibility(self):
        if self.api_key_input.echoMode() == QLineEdit.EchoMode.Password:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.show_key_btn.setText("Hide")
        else:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.show_key_btn.setText("Show")

    def _test_api_key(self):
        key = self.api_key_input.text().strip()
        if not key:
            QMessageBox.warning(self, "API Key Required", "Please enter a Google AI Studio API key first.")
            return
        try:
            names = self._fetch_model_names(key)
            if names:
                self._refresh_model_combos(names)
            QMessageBox.information(
                self, "Connection Successful",
                f"Connected to Google AI Studio! {len(names)} models listed.",
            )
        except Exception as e:
            QMessageBox.critical(self, "Connection Failed", f"Could not connect with this key:\n{e}")

    def _fetch_rewrite_models(self):
        """Fetch Models button: refresh both model dropdowns from the API key."""
        key = self.api_key_input.text().strip()
        if not key:
            try:
                from self_whisper.platform_win import secure_store
                key = secure_store.get_api_key() or (config.get("api_key", "") or "").strip()
            except Exception:
                key = (config.get("api_key", "") or "").strip()
        if not key:
            QMessageBox.warning(
                self, "API Key Required",
                "Enter your API key in Settings → Connection first, then Fetch Models.",
            )
            return
        try:
            names = self._fetch_model_names(key)
        except Exception as e:
            QMessageBox.critical(self, "Fetch Failed", f"Could not list models:\n{e}")
            return
        if not names:
            QMessageBox.warning(self, "No Models", "The API returned no generateContent models.")
            return
        self._refresh_model_combos(names)
        QMessageBox.information(
            self, "Models Updated",
            f"Refreshed {len(names)} models from Google AI Studio.",
        )

    @staticmethod
    def _fetch_model_names(key: str, timeout: int = 5) -> list:
        """GETs v1beta/models and returns generateContent-capable names."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return SettingsDialog._generate_content_models(data.get("models", []))

    @staticmethod
    def _generate_content_models(models: list) -> list:
        """Usable model names (without the 'models/' prefix) from /models.

        Keeps generateContent models, Live-API (bidiGenerateContent) models,
        and any Transcribe model — live-only ASR models like
        gemini-transcribe-live-1 must not vanish from the dropdowns just
        because they don't list generateContent.
        """
        names = []
        for m in models or []:
            name = (m.get("name", "") or "").replace("models/", "").strip()
            if not name or name in names:
                continue
            methods = m.get("supportedGenerationMethods", []) or []
            if (
                "generateContent" in methods
                or "bidiGenerateContent" in methods
                or "transcribe" in name
            ):
                names.append(name)
        return names

    def _refresh_model_combos(self, names: list):
        """Replaces model combo items with API-fetched models, keeping typed text."""
        names = list(names or [])
        groups = []  # (combo, items, is_preview_or_output)
        if hasattr(self, "preview_model_combo"):
            groups.append((
                self.preview_model_combo,
                [n for n in names if is_live_model(n)],
                True,
            ))
        if hasattr(self, "output_model_combo"):
            groups.append((
                self.output_model_combo,
                [n for n in names if not is_live_transcribe_model(n)],
                True,
            ))
        if hasattr(self, "rewrite_model_combo"):
            rewrite_items = [n for n in names if "transcribe" not in n]
            if not rewrite_items:
                rewrite_items = list(names)
            groups.append((self.rewrite_model_combo, rewrite_items, False))

        for combo, items, is_model_combo in groups:
            value = self._combo_value(combo)
            combo.blockSignals(True)
            try:
                combo.clear()
                if is_model_combo:
                    combo.addItem("(none)", "")
                    for name in items:
                        combo.addItem(name, name)
                else:
                    combo.addItems(items)
                if is_model_combo:
                    self._set_model_combo_value(combo, value)
                elif value:
                    self._set_model_combo_value(combo, value)
                elif combo.count():
                    combo.setCurrentIndex(0)
            finally:
                combo.blockSignals(False)

        if hasattr(self, "mode_summary"):
            self._update_mode_summary()

    def _load_values(self):
        # API key: vault first, legacy config file second (one-time migration).
        try:
            from self_whisper.platform_win import secure_store
            legacy = (config.get("api_key", "") or "").strip()
            if legacy and not secure_store.get_api_key():
                if secure_store.migrate_from_config(legacy):
                    config.set("api_key", "", auto_save=True)
            vault_key = secure_store.get_api_key()
            if secure_store.available():
                self.key_storage_hint.setText("Key is stored securely in Windows Credential Manager.")
            else:
                self.key_storage_hint.setText("Secure storage unavailable — key is kept in the local config file.")
            self.api_key_input.setText(vault_key or config.get("api_key", ""))
        except Exception:
            self.api_key_input.setText(config.get("api_key", ""))
        _preview_val = str(config.get("preview_model", "") or "").strip()
        _output_val = str(config.get("output_model", "") or "").strip()
        self._applying_preset = True
        try:
            self._set_model_combo_value(self.preview_model_combo, _preview_val)
            self._set_model_combo_value(self.output_model_combo, _output_val)
            _preset_id = preset_for_models(_preview_val, _output_val)
            _preset_idx = self.preset_combo.findData(_preset_id)
            if _preset_idx != -1:
                self.preset_combo.setCurrentIndex(_preset_idx)
            else:
                _custom_idx = self.preset_combo.findData("custom")
                if _custom_idx != -1:
                    self.preset_combo.setCurrentIndex(_custom_idx)
        finally:
            self._applying_preset = False

        _tone_idx = self.tone_combo.findData(config.get("tone_mode", "off") or "off")
        if _tone_idx != -1:
            self.tone_combo.setCurrentIndex(_tone_idx)
        else:
            _off_idx = self.tone_combo.findData("off")
            if _off_idx != -1:
                self.tone_combo.setCurrentIndex(_off_idx)

        cor_idx = self.correct_combo.findData(config.get("correction_level", "high"))
        if cor_idx != -1:
            self.correct_combo.setCurrentIndex(cor_idx)

        self.sound_check.setChecked(config.get("sound_effects_enabled", True))
        self.vocab_input.setText(config.get("custom_vocabulary", ""))
        self.rewrite_check.setChecked(config.get("rewrite_enabled", False))
        self.rewrite_model_combo.setCurrentText(config.get("rewrite_model", "gemini-3.5-flash-lite"))
        self.translator_check.setChecked(config.get("translator_enabled", False))
        self.auto_hide_check.setChecked(config.get("auto_hide_hud", False))
        self.preview_check.setChecked(config.get("show_preview_text", True))
        try:
            from self_whisper.platform_win.startup import is_startup_enabled
            self.startup_check.setChecked(
                is_startup_enabled() or bool(config.get("launch_at_startup", False))
            )
        except Exception:
            self.startup_check.setChecked(bool(config.get("launch_at_startup", False)))

        inj = config.get("injection_mode", "typewriter")
        if inj == "smart_paste":
            self.smart_paste_radio.setChecked(True)
        else:
            self.typewriter_radio.setChecked(True)

        self.toggle_key_input.setText(config.get("hotkey_toggle", "<ctrl>+<shift>+<space>"))
        self.ptt_key_input.setText(config.get("hotkey_push_to_talk", "<f8>"))

        self.vad_check.setChecked(config.get("vad_enabled", False))
        vad_ms = config.get("vad_silence_ms", 1800)
        vad_idx = self.vad_silence_combo.findData(vad_ms)
        if vad_idx != -1:
            self.vad_silence_combo.setCurrentIndex(vad_idx)

        dev_idx = config.get("input_device_index")
        if dev_idx is None or dev_idx == -1:
            self.device_combo.setCurrentIndex(0)
        else:
            for i in range(self.device_combo.count()):
                if self.device_combo.itemData(i) == dev_idx:
                    self.device_combo.setCurrentIndex(i)
                    break

        if hasattr(self, "mode_summary"):
            self._update_mode_summary()

        # Final dependent-control states, after rewrite/tone/translator/VAD
        # values above have all been loaded (signal-driven intermediate
        # updates during this method may have seen stale states).
        self._update_rewrite_model_enabled()
        self._update_vad_silence_enabled()

    def _save_values(self):
        preview = self._combo_value(self.preview_model_combo)
        output = self._combo_value(self.output_model_combo)
        eng, live_m, batch_m = resolve_plan_from_models(preview, output)
        if not eng:
            QMessageBox.warning(
                self, "No model selected",
                "Pick a preview model, an output model, or both before saving.",
            )
            return
        self._stop_key_capture(silent=True)
        self._stop_mic_test()

        chosen_device = self.device_combo.currentData()
        if chosen_device == -1:
            chosen_device = None

        inj_mode = "smart_paste" if self.smart_paste_radio.isChecked() else "typewriter"

        # API key: prefer the Windows Credential Manager vault; only keep it
        # in the plain config file when no vault backend is available.
        typed_key = self.api_key_input.text().strip()
        try:
            from self_whisper.platform_win import secure_store
            if secure_store.available():
                secure_store.set_api_key(typed_key)
                stored_key = ""  # never persist plain text when vault works
            else:
                stored_key = typed_key
        except Exception:
            stored_key = typed_key

        startup_on = self.startup_check.isChecked()
        try:
            from self_whisper.platform_win.startup import set_startup_enabled
            set_startup_enabled(startup_on)
        except Exception:
            pass

        updates = {
            "api_key": stored_key,
            "preview_model": preview,
            "output_model": output,
            "tone_mode": self.tone_combo.currentData() or "off",
            "model": live_m or batch_m or config.get("model", ""),
            "transcription_engine": eng,
            "fallback_model": config.get("fallback_model", "gemini-transcribe-1"),
            # language_mode intentionally untouched: picked from bar/tray menu.
            "correction_level": self.correct_combo.currentData(),
            "custom_vocabulary": self.vocab_input.text().strip(),
            "rewrite_enabled": self.rewrite_check.isChecked(),
            "rewrite_model": self.rewrite_model_combo.currentText().strip() or "gemini-3.5-flash-lite",
            "translator_enabled": self.translator_check.isChecked(),
            "sound_effects_enabled": self.sound_check.isChecked(),
            "auto_hide_hud": self.auto_hide_check.isChecked(),
            "show_preview_text": self.preview_check.isChecked(),
            "launch_at_startup": startup_on,
            "injection_mode": inj_mode,
            "hotkey_toggle": self.toggle_key_input.text().strip(),
            "hotkey_push_to_talk": self.ptt_key_input.text().strip(),
            "input_device_index": chosen_device,
            "vad_enabled": self.vad_check.isChecked(),
            "vad_silence_ms": self.vad_silence_combo.currentData(),
        }

        config.update(updates, auto_save=True)
        self.settings_saved.emit()
        self.accept()
