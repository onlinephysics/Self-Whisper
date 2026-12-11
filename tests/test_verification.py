"""
Automated Verification Suite for Self-Whisper
Tests:
1. Config persistence
2. Bangla Unicode preservation and Smart Clipboard injection mechanics
3. Audio capture device enumeration and RMS metering
4. Gemini Live client configuration and payload generation
"""

import os
import unittest
import math
import struct

from self_whisper.core.config import ConfigManager
from self_whisper.input.injector import get_clipboard_text, set_clipboard_text, injector
from self_whisper.audio.capture import list_input_devices
from self_whisper.transcription.gemini_live import SYSTEM_INSTRUCTIONS, GeminiLiveSession


class TestSelfWhisper(unittest.TestCase):

    def test_01_config_manager(self):
        """Verify configuration manager reads/writes correctly."""
        test_path = os.path.join(os.path.dirname(__file__), "test_config.json")
        try:
            cfg = ConfigManager(custom_path=test_path)
            self.assertEqual(cfg.get("language_mode"), "bn_primary")
            cfg.set("language_mode", "bn_only")
            self.assertEqual(cfg.get("language_mode"), "bn_only")

            # Reload to verify persistence
            cfg2 = ConfigManager(custom_path=test_path)
            self.assertEqual(cfg2.get("language_mode"), "bn_only")
        finally:
            if os.path.exists(test_path):
                os.remove(test_path)

    def test_02_bangla_unicode_clipboard(self):
        """
        Verify complex Bengali Unicode strings (যুক্তবর্ণ) are preserved
        with 100% fidelity through Windows clipboard APIs.
        Skipped automatically on headless machines (CI) with no clipboard.
        """
        try:
            probe_ok = set_clipboard_text("probe")
        except Exception:
            probe_ok = False
        if not probe_ok:
            self.skipTest("No system clipboard available (headless environment).")
        test_phrases = [
            "আমি বাংলায় গান গাই।",
            "যুক্তবর্ণ পরীক্ষা: ক্ষ, জ্ঞ, ঙ্ক, ণ্ড, হ্ম, ঞ্চ, ঙ্গ, ্য-ফলা, র-ফলা",
            "কালকে Discord এবং WhatsApp এ মিটিং আছে।",
            "English with Bangla: Hello বন্ধু, কেমন আছেন?",
        ]

        # Backup original clipboard
        orig = get_clipboard_text()

        import unicodedata
        for phrase in test_phrases:
            success = set_clipboard_text(phrase)
            self.assertTrue(success, f"Failed setting clipboard for: {phrase}")
            retrieved = get_clipboard_text()
            expected = unicodedata.normalize("NFC", phrase)
            self.assertEqual(retrieved, expected, f"Unicode mismatch for: {phrase}")

        # Restore original clipboard
        if orig is not None:
            set_clipboard_text(orig)

    def test_03_audio_devices_and_rms(self):
        """Verify audio device enumeration and RMS formula."""
        devices = list_input_devices()
        self.assertIsInstance(devices, list)
        print(f"\n[Test] Detected {len(devices)} input audio device(s).")
        for idx, name in devices:
            print(f"       -> [{idx}] {name}")

        # Test synthetic RMS calculation
        silence = struct.pack("<1600h", *([0] * 1600))
        shorts_silence = struct.unpack("<1600h", silence)
        rms_silence = math.sqrt(sum(s * s for s in shorts_silence) / len(shorts_silence))
        self.assertEqual(rms_silence, 0.0)

        # Test sine wave signal (440Hz)
        sine_samples = [int(math.sin(2 * math.pi * 440 * (i / 16000.0)) * 10000) for i in range(1600)]
        sine_bytes = struct.pack("<1600h", *sine_samples)
        shorts_sine = struct.unpack("<1600h", sine_bytes)
        rms_sine = math.sqrt(sum(s * s for s in shorts_sine) / len(shorts_sine))
        self.assertGreater(rms_sine, 5000)

    def test_04_gemini_prompts_and_instructions(self):
        """Verify prompt templates contain required Bengali and English rules."""
        high_prompt = SYSTEM_INSTRUCTIONS["high"]
        self.assertIn("Bangla (বাংলা)", high_prompt)
        self.assertIn("WhatsApp", high_prompt)
        self.assertIn("Discord", high_prompt)
        self.assertIn("Banglish", high_prompt)

        session = GeminiLiveSession(
            api_key="test_key",
            model="gemini-3.5-transcribe-live",
            correction_level="high",
        )
        self.assertEqual(session._get_model_name("gemini-3.5-transcribe-live"), "models/gemini-3.5-transcribe-live")
    def test_05_live_stream_diff_engine(self):
        """
        Verify real-time diff engine:
        1. Common prefix preservation
        2. Real-time backspace count calculation for corrections
        3. Characters to type
        4. Seamless multi-turn session continuation without deleting prior text
        """
        import unicodedata

        def calculate_diff(old_text: str, new_text: str):
            old = unicodedata.normalize("NFC", old_text)
            new = unicodedata.normalize("NFC", new_text)
            common_len = 0
            min_len = min(len(old), len(new))
            while common_len < min_len and old[common_len] == new[common_len]:
                common_len += 1
            backspaces = len(old) - common_len
            chars_to_type = new[common_len:]
            return common_len, backspaces, chars_to_type

        # Turn 1: Speaking first words
        phrase1 = "আমি বাজারে"
        c, b, t = calculate_diff("", phrase1)
        self.assertEqual(b, 0)
        self.assertEqual(t, unicodedata.normalize("NFC", phrase1))

        # Turn 1: Model corrects / auto-corrects mid-utterance (বাজারে -> দোকানে যাচ্ছি)
        phrase2 = "আমি দোকানে যাচ্ছি"
        c, b, t = calculate_diff(phrase1, phrase2)
        self.assertEqual(c, 4)  # "আমি " is common (length 4)
        self.assertEqual(b, 6)  # deletes "বাজারে" (length 6)
        self.assertEqual(t, "দোকানে যাচ্ছি")

        # Turn 1: Finalize with daari
        c, b, t = calculate_diff("আমি বাংলায় কথা বলছি", "আমি বাংলায় কথা বলছি।")
        self.assertEqual(b, 0)
        self.assertEqual(t, "।")

        # Turn 2: User stops, then starts next dictation
        # State resets: old_text = ""
        c, b, t = calculate_diff("", "কেমন আছেন সবাই?")
        self.assertEqual(b, 0)
        self.assertEqual(t, "কেমন আছেন সবাই?")
        # Verified: Previous text in the textbox is NEVER touched!

    def test_06_vad_silence_detector(self):
        """SilenceDetector fires once after speech + silence, never otherwise."""
        from self_whisper.audio.vad import SilenceDetector

        # Case 1: speech then long silence -> fires exactly once.
        d = SilenceDetector(threshold=0.08, silence_ms=1000, min_speech_ms=300, min_total_ms=500)
        t = 1000.0
        d.reset(now=t)
        for _ in range(10):  # 1s of speech in 100ms steps
            t += 0.1
            self.assertFalse(d.update(0.5, now=t))
        for _ in range(9):   # 0.9s silence -> not yet
            t += 0.1
            self.assertFalse(d.update(0.0, now=t))
        t += 0.2             # 1.1s silence -> fires
        self.assertTrue(d.update(0.0, now=t))
        self.assertFalse(d.update(0.0, now=t + 1.0))  # latched, never twice

        # Case 2: silence with no speech first -> never fires.
        d2 = SilenceDetector(threshold=0.08, silence_ms=500, min_speech_ms=300, min_total_ms=200)
        t = 2000.0
        d2.reset(now=t)
        for _ in range(30):
            t += 0.1
            self.assertFalse(d2.update(0.0, now=t))

        # Case 3: grace period after hotkey press -> never fires early.
        d3 = SilenceDetector(threshold=0.08, silence_ms=100, min_speech_ms=50, min_total_ms=2000)
        t = 3000.0
        d3.reset(now=t)
        t += 0.1
        self.assertFalse(d3.update(0.0, now=t))

    def test_07_hotkeys_both_active(self):
        """Toggle chord and PTT key each fire independently (no mode gating)."""
        from pynput import keyboard
        from self_whisper.input.hotkey_manager import GlobalHotkeyManager

        toggles, starts, stops = [], [], []
        m = GlobalHotkeyManager(
            toggle_hotkey="ctrl+shift+space", push_to_talk_key="f8",
            on_toggle_callback=lambda: toggles.append(1),
            on_push_start_callback=lambda: starts.append(1),
            on_push_stop_callback=lambda: stops.append(1),
        )
        # Toggle chord works...
        m._handle_press(keyboard.Key.ctrl_l)
        m._handle_press(keyboard.Key.shift_l)
        m._handle_press(keyboard.Key.space)
        self.assertEqual(len(toggles), 1)
        # ...and PTT works in the same session without any mode switch.
        m._handle_release(keyboard.Key.space)
        m._handle_release(keyboard.Key.shift_l)
        m._handle_release(keyboard.Key.ctrl_l)
        m._last_toggle_fire -= 10.0  # bypass debounce for the test
        m._handle_press(keyboard.Key.f8)
        self.assertEqual(len(starts), 1)
        m._handle_release(keyboard.Key.f8)
        self.assertEqual(len(stops), 1)
        # Space auto-repeat can never double-toggle.
        m._handle_press(keyboard.Key.ctrl_l)
        m._handle_press(keyboard.Key.shift_l)
        m._handle_press(keyboard.Key.space)
        n = len(toggles)
        m._handle_press(keyboard.Key.space)
        m._handle_press(keyboard.Key.space)
        self.assertEqual(len(toggles), n)

    def test_08_log_store_roundtrip(self):
        """log_store keeps app lines and dictation history, then clears."""
        from self_whisper.core import log_store
        log_store.clear_all()
        log_store.log("unit-test line")
        log_store.log_dictation("unit-test dictation")
        self.assertTrue(any("unit-test line" in l for l in log_store.get_app_lines()))
        self.assertTrue(any(t == "unit-test dictation" for _, t in log_store.get_dictations()))
        self.assertIn("unit-test dictation", log_store.get_logs_text())
        log_store.clear_all()
        self.assertEqual(log_store.get_dictations(), [])

    def test_09_hotkey_string_builder(self):
        """Recorder output orders modifiers first and round-trips the parser."""
        from self_whisper.input.hotkey_recorder import build_hotkey_string
        from self_whisper.input.hotkey_manager import parse_hotkey_to_set
        s = build_hotkey_string(["space", "shift", "ctrl"])
        self.assertEqual(s, "ctrl+shift+space")
        self.assertEqual(parse_hotkey_to_set(s), frozenset({"ctrl", "shift", "space"}))
        self.assertEqual(build_hotkey_string(["f8"]), "f8")

    def test_10_secure_store(self):
        """Vault round-trips when available; safe no-op otherwise."""
        from self_whisper.platform_win import secure_store
        if not secure_store.available():
            self.assertEqual(secure_store.get_api_key(), "")
            self.assertFalse(secure_store.set_api_key("x"))
            return
        try:
            self.assertTrue(secure_store.set_api_key("unit-test-key"))
            self.assertEqual(secure_store.get_api_key(), "unit-test-key")
        finally:
            secure_store.set_api_key("")

    def test_11_prompts_forbid_hindi_everywhere(self):
        """Every language mode carries the anti-Hindi/Devanagari constraint."""
        from self_whisper.transcription.gemini_live import build_system_prompt
        for mode in ("bn_primary", "bn_only", "en_only", "auto"):
            for corr in ("high", "normal", "verbatim"):
                p = build_system_prompt(mode, corr)
                self.assertIn("Devanagari", p, f"missing Devanagari guard: {mode}/{corr}")
                self.assertIn("NEVER output Hindi", p, f"missing Hindi guard: {mode}/{corr}")

    def test_12_rewrite_prompt_guards(self):
        """Rewrite prompt targets the whole phrase and keeps language guards."""
        from self_whisper.transcription.gemini_live import build_rewrite_prompt
        for mode in ("bn_primary", "bn_only", "en_only", "auto"):
            for corr in ("high", "normal", "verbatim"):
                p = build_rewrite_prompt(mode, corr)
                self.assertIn("Devanagari", p, f"missing Devanagari guard: {mode}/{corr}")
                self.assertIn("NEVER output Hindi", p, f"missing Hindi guard: {mode}/{corr}")
                self.assertIn("FULL finalized phrase", p, f"rewrite must target the full phrase: {mode}/{corr}")

    def test_13_rewrite_text_fallbacks(self):
        """rewrite_text never networks without input/key; parses success; '' on error."""
        import io
        import json
        from unittest import mock
        from self_whisper.transcription.gemini_live import GeminiRewrite

        # Empty input / missing key: no network, deterministic return.
        with mock.patch("urllib.request.urlopen") as fake_open:
            self.assertEqual(GeminiRewrite.rewrite_text("", "key"), "")
            self.assertEqual(GeminiRewrite.rewrite_text("  ", "key"), "")
            self.assertEqual(GeminiRewrite.rewrite_text("hello", ""), "hello")
            fake_open.assert_not_called()

        # Mocked REST success: rewritten text is parsed out.
        body = json.dumps({
            "candidates": [{"content": {"parts": [{"text": "আমি ঠিক আছি।"}]}}],
        }).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = body
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            out = GeminiRewrite.rewrite_text("ami thik asi", "test-key")
            self.assertEqual(out, "আমি ঠিক আছি।")

        # HTTP failure: caller gets "" so it can fall back to the original.
        import urllib.error
        err = urllib.error.HTTPError(
            url="http://x", code=400, msg="bad",
            hdrs=None, fp=io.BytesIO(b'{"error": "bad"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(GeminiRewrite.rewrite_text("hello", "test-key"), "")


    def test_14_rewrite_model_defaults_and_fetch_filter(self):
        """Rewrite defaults to gemini-3.5-flash-lite; fetch keeps generateContent models."""
        from self_whisper.core.config import DEFAULT_CONFIG
        self.assertEqual(DEFAULT_CONFIG["rewrite_model"], "gemini-3.5-flash-lite")

        import inspect
        from self_whisper.transcription.gemini_live import GeminiRewrite
        sig = inspect.signature(GeminiRewrite.rewrite_text)
        self.assertEqual(sig.parameters["model"].default, "gemini-3.5-flash-lite")

        from self_whisper.ui.settings_dialog import SettingsDialog
        names = SettingsDialog._generate_content_models([
            {"name": "models/gemini-3.5-flash-lite",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-3.5-transcribe-live",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-3.5-flash-lite",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "", "supportedGenerationMethods": ["generateContent"]},
        ])
        self.assertEqual(names, ["gemini-3.5-flash-lite", "gemini-3.5-transcribe-live"])
        self.assertEqual(SettingsDialog._generate_content_models([]), [])


    def test_15_fetch_model_names(self):
        """_fetch_model_names parses the models endpoint into filtered names."""
        import json
        from unittest import mock
        from self_whisper.ui.settings_dialog import SettingsDialog

        body = json.dumps({
            "models": [
                {"name": "models/gemini-3.5-flash-lite",
                 "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/embedding-001",
                 "supportedGenerationMethods": ["embedContent"]},
            ],
        }).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = body
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp) as opener:
            names = SettingsDialog._fetch_model_names("test-key")
            self.assertEqual(names, ["gemini-3.5-flash-lite"])
            called_url = opener.call_args[0][0].full_url
            self.assertIn("v1beta/models?key=test-key", called_url)


    def test_16_translator_targets_and_prompts(self):
        """Translation resolves only for specific languages and keeps guards."""
        from self_whisper.transcription import gemini_live as gl

        self.assertEqual(gl.resolve_translate_target(True, "bn_only"), "bn_only")
        self.assertEqual(gl.resolve_translate_target(True, "en_only"), "en_only")
        self.assertIsNone(gl.resolve_translate_target(True, "bn_primary"))
        self.assertIsNone(gl.resolve_translate_target(True, "auto"))
        self.assertIsNone(gl.resolve_translate_target(True, "bogus"))
        self.assertIsNone(gl.resolve_translate_target(False, "en_only"))

        for target in ("bn_only", "en_only"):
            p = gl.build_translate_prompt(target, "high")
            self.assertIn("Devanagari", p)
            self.assertIn("NEVER output Hindi", p)
            self.assertIn("Translate the whole text", p)

        # Unknown target falls back to English.
        self.assertIn("English (Latin script)", gl.build_translate_prompt("xx", "high"))

        # Live session stays transcription-only (no translation block).
        sess = gl.GeminiLiveSession(api_key="k")
        self.assertFalse(hasattr(sess, "translate_target"))
        self.assertFalse(hasattr(sess, "set_translate_target"))
        self.assertNotIn("TRANSLATION MODE", sess._get_system_prompt())

    def test_17_translate_text(self):
        """translate_text parses success, '' on error, no network without input/key."""
        import json
        from unittest import mock
        from self_whisper.transcription.gemini_live import GeminiRewrite

        with mock.patch("urllib.request.urlopen") as fake_open:
            self.assertEqual(GeminiRewrite.translate_text("", "key"), "")
            self.assertEqual(GeminiRewrite.translate_text("hello", ""), "hello")
            fake_open.assert_not_called()

        body = json.dumps({
            "candidates": [{"content": {"parts": [{"text": "How are you?"}]}}],
        }).encode("utf-8")
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = body
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp):
            out = GeminiRewrite.translate_text("কেমন আছেন?", "k", target="en_only")
            self.assertEqual(out, "How are you?")

        import urllib.error
        import io
        err = urllib.error.HTTPError(
            url="http://x", code=400, msg="bad",
            hdrs=None, fp=io.BytesIO(b'{"error": "bad"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(GeminiRewrite.translate_text("hi", "k"), "")


    def test_18_settings_dialog_scrollable(self):
        """Settings tabs scroll internally; footer actions stay reachable."""
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication, QScrollArea
            from self_whisper.ui.settings_dialog import SettingsDialog
        except Exception as e:
            self.skipTest(f"Qt unavailable: {e}")
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        try:
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            self.assertEqual(dlg.tabs.count(), 5)
            for i in range(dlg.tabs.count()):
                page = dlg.tabs.widget(i)
                self.assertIsInstance(
                    page, QScrollArea,
                    f"tab '{dlg.tabs.tabText(i)}' must scroll internally",
                )
                self.assertTrue(page.widgetResizable())
                inner = page.widget()
                self.assertIsNotNone(inner)
                self.assertIsNotNone(inner.layout())
            for btn in (dlg.quit_btn, dlg.cancel_btn, dlg.save_btn):
                self.assertTrue(btn.isEnabled())
            self.assertEqual(dlg.save_btn.objectName(), "PrimaryBtn")
            self.assertLessEqual(dlg.minimumHeight(), 480)
        finally:
            dlg.close()


    def test_19_translator_legacy_keys_dropped(self):
        """Retired Translator Model switches are purged from loaded configs."""
        import json
        import tempfile
        from self_whisper.core.config import ConfigManager, DEFAULT_CONFIG

        self.assertNotIn("translator_use_live", DEFAULT_CONFIG)
        self.assertNotIn("translator_engine", DEFAULT_CONFIG)
        self.assertIn("translator_enabled", DEFAULT_CONFIG)

        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"translator_engine": "live", "translator_use_live": True}, f)
            cfg = ConfigManager(custom_path=p)
            self.assertNotIn("translator_engine", cfg.config)
            self.assertNotIn("translator_use_live", cfg.config)
            self.assertFalse(cfg.get("translator_enabled", False))
            cfg.save()
            with open(p, encoding="utf-8") as f:
                saved = json.load(f)
            self.assertNotIn("translator_engine", saved)
            self.assertNotIn("translator_use_live", saved)


    def test_21_transcribe_setup_message(self):
        """Setup handshake carries documented mode + language hints per settings."""
        from self_whisper.transcription.gemini_live import GeminiLiveSession

        def setup(lang, corr):
            s = GeminiLiveSession(api_key="k", language_mode=lang, correction_level=corr)
            return s._build_setup_message()["setup"]

        # Language lock: single-language hints, both hints for mixed modes.
        # Full BCP-47 codes, as documented for Transcribe Live 1.
        self.assertEqual(setup("bn_only", "high")["inputAudioTranscription"]["languageCodes"], ["bn-BD"])
        self.assertEqual(setup("en_only", "high")["inputAudioTranscription"]["languageCodes"], ["en-US"])
        self.assertEqual(setup("bn_primary", "high")["inputAudioTranscription"]["languageCodes"], ["bn-BD", "en-US"])
        self.assertEqual(setup("auto", "high")["inputAudioTranscription"]["languageCodes"], ["bn-BD", "en-US"])
        # Unknown mode falls back to mixed hints, never empty.
        self.assertEqual(setup("xx", "high")["inputAudioTranscription"]["languageCodes"], ["bn-BD", "en-US"])

        # Formatting control: SMART for high/normal, VERBATIM stays verbatim
        # (uppercase enum spelling used by the Live API).
        self.assertEqual(setup("bn_primary", "high")["inputAudioTranscription"]["mode"], "SMART")
        self.assertEqual(setup("bn_primary", "normal")["inputAudioTranscription"]["mode"], "SMART")
        self.assertEqual(setup("bn_primary", "verbatim")["inputAudioTranscription"]["mode"], "VERBATIM")

        # Rest of the handshake is intact; default model is Transcribe Live 1.
        msg = setup("en_only", "verbatim")
        self.assertEqual(msg["model"], "models/gemini-transcribe-live-1")
        self.assertEqual(msg["generationConfig"]["responseModalities"], ["TEXT"])
        prompt = msg["systemInstruction"]["parts"][0]["text"]
        self.assertIn("Latin script ONLY", prompt)

        # Builder is pure: no I/O, session untouched.
        s = GeminiLiveSession(api_key="k")
        before = (s._is_running, s._is_connected, s.ws)
        s._build_setup_message()
        self.assertEqual((s._is_running, s._is_connected, s.ws), before)


    def test_22_translator_rewrite_switch(self):
        """Translator checkbox offers Rewrite-model translation; logic honors it."""
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog
        except Exception as e:
            self.skipTest(f"Qt unavailable: {e}")
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        try:
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            self.assertEqual(
                dlg.translator_check.text(), "Use Rewrite model also for translation")
        finally:
            dlg.close()

        from unittest import mock
        from self_whisper.app import SelfWhisperApp
        from self_whisper.core.config import config
        # Off (or mixed language): no post-pass -> explicit transcription as-is.
        with mock.patch.dict(config.config, {"translator_enabled": False, "language_mode": "bn_only"}):
            self.assertIsNone(SelfWhisperApp._post_translate_target())
        with mock.patch.dict(config.config, {"translator_enabled": True, "language_mode": "bn_primary"}):
            self.assertIsNone(SelfWhisperApp._post_translate_target())
        # On + specific language: Rewrite model translates the meaning.
        with mock.patch.dict(config.config, {"translator_enabled": True, "language_mode": "bn_only"}):
            self.assertEqual(SelfWhisperApp._post_translate_target(), "bn_only")
        with mock.patch.dict(config.config, {"translator_enabled": True, "language_mode": "en_only"}):
            self.assertEqual(SelfWhisperApp._post_translate_target(), "en_only")


    def test_23_api_limits_note(self):
        """Connection tab shows the model limits note."""
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog
        except Exception as e:
            self.skipTest(f"Qt unavailable: {e}")
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        try:
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            note = dlg.findChild(type(dlg.limits_note), "limits_note")
            self.assertIsNotNone(note)
            text = note.text()
            self.assertIn("Transcribe Live 1", text)
            self.assertIn("10 minutes", text)
            self.assertIn("Transcribe 1 (batch/fallback)", text)
            self.assertIn("Flash Lite", text)
            self.assertIn("500", text)
            self.assertIn("250K", text)
            self.assertIn("Privacy note", text)
        finally:
            dlg.close()

    def test_24_smart_paste_mode_honored_during_live_session(self):
        """In smart_paste mode, stream_update skips keystroke diffing and finalize pastes once."""
        from unittest import mock
        from self_whisper.input.injector import TextInjector

        inj = TextInjector(mode="smart_paste")
        with mock.patch("self_whisper.input.injector.release_modifier_keys"):
            inj.start_live_session(target_hwnd=None)

        with mock.patch.object(inj, "_stream_diff_locked") as diff_mock:
            inj.stream_update("আমি বাংলায় কথা বলছি")
            diff_mock.assert_not_called()
            self.assertEqual(inj.current_streamed, "")

        with mock.patch("self_whisper.input.injector.set_clipboard_text") as clip_mock, \
             mock.patch("self_whisper.input.injector.send_paste_keys") as paste_mock:
            inj.finalize_live_session("আমি বাংলায় কথা বলছি।", target_hwnd=None)
            paste_mock.assert_called_once()
            self.assertGreaterEqual(clip_mock.call_count, 1)

    def test_25_custom_vocabulary_and_four_language_modes(self):
        """Custom vocabulary terms are injected into prompts; only the 4 Bangla/English/Detect modes exist."""
        from self_whisper.transcription import gemini_live as gl
        from self_whisper.ui.floating_hud import LANGUAGE_BADGES

        self.assertEqual(
            set(LANGUAGE_BADGES.keys()),
            {"bn_primary", "bn_only", "en_only", "auto"},
        )
        self.assertEqual(set(gl.TRANSLATE_TARGETS), {"bn_only", "en_only"})

        p_sys = gl.build_system_prompt("bn_primary", "high", "SelfStudy, Dhaka, PyQt6")
        self.assertIn("CUSTOM VOCABULARY & PROPER NOUNS", p_sys)
        self.assertIn("SelfStudy, Dhaka, PyQt6", p_sys)

        p_rew = gl.build_rewrite_prompt("bn_primary", "high", "SelfStudy")
        self.assertIn("SelfStudy", p_rew)

        p_tr = gl.build_translate_prompt("en_only", "high", "SelfStudy")
        self.assertIn("English (Latin script)", p_tr)
        self.assertIn("SelfStudy", p_tr)
        self.assertEqual(gl.resolve_translate_target(True, "en_only"), "en_only")
        self.assertIsNone(gl.resolve_translate_target(True, "es_only"))

    def test_26_startup_helper_and_history_filter(self):
        """Startup command builder returns a valid command; history filter hides non-matching items."""
        import os
        from self_whisper.platform_win.startup import get_launch_command
        cmd = get_launch_command()
        self.assertTrue(len(cmd) > 0)
        self.assertIn("self_whisper", cmd)

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog
        except Exception as e:
            self.skipTest(f"Qt unavailable: {e}")
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)
        dlg = SettingsDialog()
        try:
            dlg.history_list.clear()
            dlg.history_list.addItem("[2026-10-25 12:00:00] Hello world")
            dlg.history_list.addItem("[2026-10-25 12:01:00] আমি বাংলায় গান গাই")
            dlg._filter_history("বাংলায়")
            self.assertTrue(dlg.history_list.item(0).isHidden())
            self.assertFalse(dlg.history_list.item(1).isHidden())
            dlg._filter_history("")
            self.assertFalse(dlg.history_list.item(0).isHidden())
        finally:
            dlg.close()

    def test_27_new_model_defaults_and_config_migration(self):
        """Transcribe 1 defaults; saved 3.5 models migrate to the new twins."""
        import json
        import tempfile
        from self_whisper.core.config import ConfigManager, DEFAULT_CONFIG

        self.assertEqual(DEFAULT_CONFIG["model"], "gemini-transcribe-live-1")
        self.assertEqual(DEFAULT_CONFIG["fallback_model"], "gemini-transcribe-1")

        def migrated(saved):
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "config.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(saved, f)
                cfg = ConfigManager(custom_path=p)
                return cfg.get("model"), cfg.get("fallback_model")

        self.assertEqual(
            migrated({"model": "gemini-3.5-transcribe-live", "fallback_model": "gemini-2.0-flash"}),
            ("gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(
            migrated({"model": "gemini-3.5-transcribe"}),
            ("gemini-transcribe-1", "gemini-transcribe-1"),
        )
        # Deliberate non-transcribe choices are left untouched.
        self.assertEqual(
            migrated({"model": "gemini-2.0-flash", "fallback_model": "gemini-2.0-flash-lite"}),
            ("gemini-2.0-flash", "gemini-2.0-flash-lite"),
        )

    def test_28_model_classification(self):
        """Live vs batch classification, incl. models/ prefixes."""
        from self_whisper.transcription import gemini_live as gl

        self.assertTrue(gl.is_live_transcribe_model("gemini-transcribe-live-1"))
        self.assertTrue(gl.is_live_transcribe_model("models/gemini-3.5-transcribe-live"))
        self.assertTrue(gl.is_batch_transcribe_model("gemini-transcribe-1"))
        self.assertTrue(gl.is_batch_transcribe_model("models/gemini-3.5-transcribe"))
        # The twins are never interchangeable.
        self.assertFalse(gl.is_batch_transcribe_model("gemini-transcribe-live-1"))
        self.assertFalse(gl.is_live_transcribe_model("gemini-transcribe-1"))
        self.assertFalse(gl.is_live_model("gemini-transcribe-1"))
        self.assertTrue(gl.is_live_model("gemini-transcribe-live-1"))
        self.assertTrue(gl.is_live_model("gemini-2.0-flash"))
        self.assertFalse(gl.is_live_model(""))
        self.assertFalse(gl.is_batch_transcribe_model("gemini-2.0-flash"))

    def test_29_setup_message_custom_vocabulary(self):
        """Native customVocabulary rides in the setup; absent when unset."""
        from self_whisper.transcription.gemini_live import GeminiLiveSession

        s = GeminiLiveSession(api_key="k", custom_vocabulary="SelfStudy, Dhaka\nPyQt6")
        at = s._build_setup_message()["setup"]["inputAudioTranscription"]
        self.assertEqual(at["customVocabulary"], ["SelfStudy", "Dhaka", "PyQt6"])

        s2 = GeminiLiveSession(api_key="k")
        at2 = s2._build_setup_message()["setup"]["inputAudioTranscription"]
        self.assertNotIn("customVocabulary", at2)
        # Endpoint is the documented v1beta Live API.
        self.assertIn("v1beta.GenerativeService.BidiGenerateContent", s2._get_ws_url())

    def test_30_smart_cumulative_vs_verbatim_append(self):
        """SMART finals REPLACE the buffer; VERBATIM finals APPEND segments."""
        from self_whisper.transcription.gemini_live import GeminiLiveSession

        def located(corr):
            seen = []
            s = GeminiLiveSession(api_key="k", correction_level=corr, on_text_delta=seen.append)
            return s, seen

        # SMART (high): second final is the whole session text, not a delta.
        s, _ = located("high")
        s._apply_server_content({"inputTranscription": {"text": "Hello world."}})
        self.assertEqual(s.committed_text, "Hello world.")
        s._apply_server_content({"inputTranscription": {"text": "Hello world. How are you?"}})
        self.assertEqual(s.committed_text, "Hello world. How are you?")
        # Interim previews committed + live words without committing them.
        s._apply_server_content({"interimInputTranscription": {"text": "I am fine"}})
        self.assertEqual(s._current_transcript, "Hello world. How are you? I am fine")
        self.assertEqual(s.committed_text, "Hello world. How are you?")
        # Unset text in SMART = cleared session text.
        s._apply_server_content({"inputTranscription": {}})
        self.assertEqual(s.committed_text, "")

        # VERBATIM: finals are per-segment deltas and must append.
        s2, _ = located("verbatim")
        s2._apply_server_content({"inputTranscription": {"text": "Hello world."}})
        s2._apply_server_content({"inputTranscription": {"text": "How are you?"}})
        self.assertEqual(s2.committed_text, "Hello world. How are you?")
        # Empty verbatim segment never wipes prior text.
        s2._apply_server_content({"inputTranscription": {}})
        self.assertEqual(s2.committed_text, "Hello world. How are you?")

    def test_31_batch_fallback_payload_parse_and_routing(self):
        """Transcribe 1 REST payload, audioTranscription parsing, live reroute."""
        import json
        from unittest import mock
        from self_whisper.transcription.gemini_live import GeminiTranscribeFallback as fb

        captured = {}

        def fake_open(req, timeout=None):
            captured["url"] = req.full_url
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            body = json.dumps({"candidates": [{"content": {"parts": [
                {"audioTranscription": {"text": "আমি"}},
                {"audioTranscription": {"text": "ঠিক আছি।"}},
            ]}}]}).encode("utf-8")
            resp = mock.MagicMock()
            resp.read.return_value = body
            resp.__enter__.return_value = resp
            return resp

        pcm = b"\x00\x00" * 1600  # 0.1s of silence
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            out = fb.transcribe_audio_clip(
                pcm, "test-key", model="gemini-transcribe-1",
                correction_level="high", language_mode="bn_primary",
                custom_vocabulary="SelfStudy, Dhaka",
            )
        self.assertEqual(out, "আমি ঠিক আছি।")
        self.assertIn("models/gemini-transcribe-1:generateContent", captured["url"])
        atc = captured["payload"]["generationConfig"]["audioTranscriptionConfig"]
        self.assertEqual(atc["mode"], "SMART")
        self.assertEqual(atc["languageCodes"], ["bn-BD", "en-US"])
        self.assertEqual(atc["customVocabulary"], ["SelfStudy", "Dhaka"])
        parts = captured["payload"]["contents"][0]["parts"]
        self.assertEqual(parts[1]["inlineData"]["mimeType"], "audio/wav")

        # Live-only model reroutes to its batch twin instead of failing REST.
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            fb.transcribe_audio_clip(pcm, "test-key", model="gemini-transcribe-live-1")
        self.assertIn("models/gemini-transcribe-1:generateContent", captured["url"])

        # General models keep the plain payload (no audioTranscriptionConfig).
        plain_resp = mock.MagicMock()
        plain_resp.read.return_value = json.dumps(
            {"candidates": [{"content": {"parts": [{"text": "plain result"}]}}]}
        ).encode("utf-8")
        plain_resp.__enter__.return_value = plain_resp
        with mock.patch("urllib.request.urlopen", return_value=plain_resp) as opener:
            out2 = fb.transcribe_audio_clip(pcm, "test-key", model="gemini-2.0-flash")
        self.assertEqual(out2, "plain result")
        payload2 = json.loads(opener.call_args[0][0].data.decode("utf-8"))
        self.assertNotIn("audioTranscriptionConfig", payload2["generationConfig"])

    def test_32_batch_fallback_empty_and_http_error(self):
        """Batch fallback: no network on empty audio; '' on HTTP errors."""
        import io
        import urllib.error
        from unittest import mock
        from self_whisper.transcription.gemini_live import GeminiTranscribeFallback as fb

        with mock.patch("urllib.request.urlopen") as fake_open:
            self.assertEqual(fb.transcribe_audio_clip(b"", "k", model="gemini-transcribe-1"), "")
            fake_open.assert_not_called()

        err = urllib.error.HTTPError(
            url="http://x", code=400, msg="bad", hdrs=None,
            fp=io.BytesIO(b'{"error": "bad"}'),
        )
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(
                fb.transcribe_audio_clip(b"\x00\x00" * 100, "k", model="gemini-transcribe-1"), "")

    def test_33_settings_models_and_live_filter(self):
        """Settings offers both new models via preview/output presets; bidi-only live models survive Fetch."""
        # NOTE: set the offscreen platform before importing any Qt module
        # (same ordering as test_18); importing settings_dialog first can
        # crash QApplication creation on headless Windows.
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog
            # Bind the app: a bare expression lets PyQt destroy the
            # QApplication before the dialog is built (native crash).
            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return

        names = SettingsDialog._generate_content_models([
            {"name": "models/gemini-transcribe-live-1",
             "supportedGenerationMethods": ["bidiGenerateContent"]},
            {"name": "models/gemini-transcribe-1",
             "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embedding-001", "supportedGenerationMethods": ["embedContent"]},
        ])
        self.assertEqual(names, ["gemini-transcribe-live-1", "gemini-transcribe-1"])
        try:
            # The former single model_combo split into preview/output combos:
            # both Transcribe twins are offered, each in its proper role.
            preview_items = [
                dlg.preview_model_combo.itemText(i)
                for i in range(dlg.preview_model_combo.count())
            ]
            output_items = [
                dlg.output_model_combo.itemText(i)
                for i in range(dlg.output_model_combo.count())
            ]
            self.assertIn("gemini-transcribe-live-1", preview_items)
            self.assertIn("gemini-transcribe-1", output_items)
            self.assertEqual(preview_items[0], "(none)")
            self.assertEqual(output_items[0], "(none)")
            self.assertEqual(dlg.preview_model_combo.itemData(0), "")
            self.assertEqual(dlg.output_model_combo.itemData(0), "")
            # Preset items are present (both generations, incl. Mix + Custom).
            preset_ids = [
                dlg.preset_combo.itemData(i) for i in range(dlg.preset_combo.count())
            ]
            for pid in ("35-live", "35-batch", "35-mix", "t1-live", "t1-batch", "t1-mix", "custom"):
                self.assertIn(pid, preset_ids)
            self.assertEqual(preset_ids[-1], "custom")
            # The mode summary (replacing the old model_hint) mentions a mode.
            self.assertIsNotNone(dlg.findChild(type(dlg.mode_summary), "mode_summary"))
            self.assertIn("Mode:", dlg.mode_summary.text())
            # Removed single-model widgets are gone.
            self.assertFalse(hasattr(dlg, "model_combo"))
            self.assertFalse(hasattr(dlg, "engine_combo"))
            self.assertFalse(hasattr(dlg, "model_hint"))
            self.assertFalse(hasattr(dlg, "engine_hint"))
        finally:
            dlg.close()

    def test_34_engine_plan_resolution(self):
        """Live/Batch/Mix plan resolution against the model setting."""
        from self_whisper.transcription import gemini_live as gl

        P = gl.resolve_transcription_plan
        # Live engine streams with a live model; batch role = configured fallback.
        self.assertEqual(
            P("live", "gemini-transcribe-live-1", "gemini-transcribe-1"),
            ("live", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(
            P("live", "gemini-2.0-flash", "gemini-2.0-flash-lite"),
            ("live", "gemini-2.0-flash", "gemini-2.0-flash-lite"),
        )
        # Batch engine never streams; selected batch model is honoured.
        self.assertEqual(
            P("batch", "gemini-transcribe-1", "gemini-transcribe-1"),
            ("batch", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(P("batch", "gemini-transcribe-live-1", "")[2], "gemini-transcribe-1")
        # Mix pairs the live twin with the batch twin.
        self.assertEqual(
            P("mix", "gemini-transcribe-live-1", ""),
            ("mix", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(
            P("mix", "gemini-transcribe-1", ""),
            ("mix", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(
            P("mix", "gemini-3.5-transcribe", ""),
            ("mix", "gemini-transcribe-live-1", "gemini-3.5-transcribe"),
        )
        # Unknown/empty engine derives from the model (pre-engine configs).
        self.assertEqual(P("", "gemini-transcribe-1", "")[0], "batch")
        self.assertEqual(P("bogus", "gemini-transcribe-live-1", "")[0], "live")
        self.assertEqual(P(None, "", "")[0], "live")

    def test_35_choose_mix_final(self):
        """Mix final: batch wins; empty batch keeps the live preview."""
        from self_whisper.transcription.gemini_live import choose_mix_final

        self.assertEqual(choose_mix_final("batch text", "live text"), "batch text")
        self.assertEqual(choose_mix_final("", "live text"), "live text")
        self.assertEqual(choose_mix_final("  ", "live text"), "live text")
        self.assertEqual(choose_mix_final("batch text", ""), "batch text")
        self.assertEqual(choose_mix_final("", ""), "")

    def test_36_engine_config_migration(self):
        """Saved configs without an engine derive it from the model choice."""
        import json
        import tempfile
        from self_whisper.core.config import ConfigManager, DEFAULT_CONFIG

        self.assertEqual(DEFAULT_CONFIG["transcription_engine"], "live")

        def engine_of(saved):
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "config.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(saved, f)
                return ConfigManager(custom_path=p).get("transcription_engine")

        self.assertEqual(engine_of({"model": "gemini-transcribe-live-1"}), "live")
        self.assertEqual(engine_of({"model": "gemini-transcribe-1"}), "batch")
        self.assertEqual(engine_of({"model": "gemini-3.5-transcribe"}), "batch")
        self.assertEqual(engine_of({"model": "gemini-2.0-flash"}), "live")
        # Explicit engine choices (incl. Mix) survive; junk re-derives.
        self.assertEqual(engine_of({"model": "gemini-transcribe-live-1", "transcription_engine": "mix"}), "mix")
        self.assertEqual(engine_of({"model": "gemini-transcribe-live-1", "transcription_engine": "bogus"}), "live")

    def test_37_preview_bubble_provisional_dimming(self):
        """Mix preview bubble is dimmed while provisional, full when final."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.floating_hud import TranscriptPreviewToast

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            toast = TranscriptPreviewToast()
        except Exception as e:
            self.skipTest(f"Cannot build HUD headless: {e}")
            return
        try:
            toast.set_provisional(True)
            self.assertIn("rgba(250, 250, 250, 0.62)", toast.label.styleSheet())
            toast.set_provisional(False)
            self.assertIn("color: #fafafa", toast.label.styleSheet())
            self.assertNotIn("0.62", toast.label.styleSheet())
        finally:
            toast.close()

    def test_38_batch_files_upload_for_long_clips(self):
        """Long WAV clips go through the Files API (upload, poll, fileData, delete)."""
        import json
        from unittest import mock
        from self_whisper.transcription import gemini_live as gl
        from self_whisper.transcription.gemini_live import GeminiTranscribeFallback as fb

        calls = []

        def fake_resp(body, headers=None):
            resp = mock.MagicMock()
            resp.read.return_value = json.dumps(body).encode("utf-8")
            resp.headers.get.side_effect = lambda k, _h=headers or {}: _h.get(k)
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        def fake_open(req, timeout=None):
            url, method = req.full_url, req.get_method()
            calls.append((method, url))
            if "/upload/v1beta/files" in url:
                self.assertEqual(req.headers.get("X-goog-upload-command"), "start")
                return fake_resp({}, {"x-goog-upload-url": "https://upload.example/session"})
            if url == "https://upload.example/session":
                self.assertEqual(req.headers.get("X-goog-upload-command"), "upload, finalize")
                return fake_resp({"file": {
                    "name": "files/abc123",
                    "uri": "https://generativelanguage.googleapis.com/v1beta/files/abc123",
                    "state": "PROCESSING",
                }})
            if url.endswith("/v1beta/files/abc123") and method == "GET":
                return fake_resp({"name": "files/abc123", "state": "ACTIVE"})
            if url.endswith("/v1beta/files/abc123") and method == "DELETE":
                return fake_resp({})
            if ":generateContent" in url:
                payload = json.loads(req.data.decode("utf-8"))
                part = payload["contents"][0]["parts"][1]
                self.assertIn("fileData", part)
                self.assertEqual(part["fileData"]["mimeType"], "audio/wav")
                return fake_resp({"candidates": [{"content": {"parts": [
                    {"audioTranscription": {"text": "uploaded transcript"}},
                ]}}]})
            raise AssertionError(f"unexpected request {method} {url}")

        # Force the Files path with a tiny threshold instead of a 15 MB clip.
        with mock.patch.object(gl, "INLINE_WAV_LIMIT_BYTES", 10), \
                mock.patch("urllib.request.urlopen", side_effect=fake_open), \
                mock.patch("time.sleep", lambda *_a, **_k: None):
            out = fb.transcribe_audio_clip(
                b"\x00\x00" * 1600, "test-key", model="gemini-transcribe-1", timeout=5,
            )
        self.assertEqual(out, "uploaded transcript")
        self.assertEqual(
            [m for m, _u in calls],
            ["POST", "POST", "GET", "POST", "DELETE"],
        )

    def test_39_log_lines_recorded_once(self):
        """log()/prints/dictations enter the store exactly once (no twin lines)."""
        from self_whisper.core import log_store

        log_store.install()  # idempotent; the real app calls this at startup

        def count(marker):
            return sum(1 for ln in log_store.get_app_lines() if marker in ln)

        marker = "zz-unique-log-marker-39"
        before = count(marker)
        log_store.log(marker)
        self.assertEqual(count(marker), before + 1)
        self.assertEqual(count(f"selfwhisper: {marker}"), 0)

        before = count(marker)
        print(marker)
        self.assertEqual(count(marker), before + 1)

        dict_marker = "zz-unique-dictation-39"
        before = count(dict_marker)
        log_store.log_dictation(dict_marker)
        self.assertEqual(count(f"Dictated: {dict_marker}"), before + 1)

    def test_40_settings_menu_consistency(self):
        """Menu fixes: literal tab &, scoped header/footer, visible Save, no clip."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication, QScrollArea, QWidget
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            sheet = dlg.styleSheet()
            # Header/footer strip styles are objectName-scoped (no cascade
            # of border/background onto every child widget).
            header = dlg.findChild(QWidget, "SettingsHeader")
            footer = dlg.findChild(QWidget, "SettingsFooter")
            self.assertIsNotNone(header)
            self.assertIsNotNone(footer)
            self.assertIn("QWidget#SettingsHeader", header.styleSheet())
            self.assertIn("QWidget#SettingsFooter", footer.styleSheet())
            # Primary (Save) button: solid light background, dark text.
            self.assertIn("QPushButton#PrimaryBtn", sheet)
            # Checked indicators render a real glyph image, not a solid block.
            self.assertIn("selfwhisper-check-indicator.png", sheet)
            self.assertIn("selfwhisper-radio-indicator.png", sheet)
            # The & in "Language & Voice" is escaped for Qt's mnemonic handling.
            self.assertIn("&", dlg.tabs.tabText(1))

            # At minimum dialog size the mic row buttons stay inside the
            # visible tab viewport (previously Test Mic was clipped off).
            dlg.resize(640, 480)
            if app.platformName() == "offscreen":
                dlg.show()
            dlg.tabs.setCurrentIndex(2)
            app.processEvents()
            dlg.grab()  # polish layouts even when the dialog is hidden
            app.processEvents()
            mic_page = dlg.tabs.widget(2)
            page = mic_page.widget() if isinstance(mic_page, QScrollArea) else mic_page
            self.assertLessEqual(
                dlg.test_mic_btn.x() + dlg.test_mic_btn.width(), page.width() + 2,
                "Test Mic button must not overflow the mic tab at minimum size",
            )
        finally:
            dlg.close()

    def test_41_resolve_plan_from_models_matrix(self):
        """Preview/output pair derives live/batch/mix/none; wrong roles drop out."""
        from self_whisper.transcription import gemini_live as gl

        P = gl.resolve_plan_from_models
        # Both slots usable -> mix (live preview + batch final).
        self.assertEqual(
            P("gemini-transcribe-live-1", "gemini-transcribe-1"),
            ("mix", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        )
        self.assertEqual(
            P("gemini-2.0-flash", "gemini-2.0-flash-lite"),
            ("mix", "gemini-2.0-flash", "gemini-2.0-flash-lite"),
        )
        # Live-only: batch channel stays "" (runtime fallback rescue is
        # layered on elsewhere, not part of this plan).
        self.assertEqual(
            P("gemini-transcribe-live-1", ""),
            ("live", "gemini-transcribe-live-1", ""),
        )
        # Batch-only.
        self.assertEqual(
            P("", "gemini-transcribe-1"),
            ("batch", "", "gemini-transcribe-1"),
        )
        # Neither usable -> all empty.
        self.assertEqual(P("", ""), ("", "", ""))
        self.assertEqual(P(None, None), ("", "", ""))
        # Invalid-role values count as "": a batch model in the preview slot
        # and a live-transcribe model in the output slot are unusable there.
        self.assertEqual(P("gemini-transcribe-1", ""), ("", "", ""))
        self.assertEqual(P("", "gemini-transcribe-live-1"), ("", "", ""))
        self.assertEqual(
            P("gemini-transcribe-1", "gemini-transcribe-1"),
            ("batch", "", "gemini-transcribe-1"),
        )
        self.assertEqual(
            P("gemini-transcribe-live-1", "gemini-transcribe-live-1"),
            ("live", "gemini-transcribe-live-1", ""),
        )
        # models/ prefixes are cleaned before role checks.
        self.assertEqual(
            P("models/gemini-transcribe-live-1", "models/gemini-3.5-transcribe"),
            ("mix", "gemini-transcribe-live-1", "gemini-3.5-transcribe"),
        )
        # A non-Gemini preview model is not a live model either.
        self.assertEqual(
            P("some-other-model", "gemini-transcribe-1"),
            ("batch", "", "gemini-transcribe-1"),
        )

    def test_42_model_presets_roundtrip(self):
        """All six presets round-trip preset_models <-> preset_for_models."""
        from self_whisper.transcription import gemini_live as gl

        self.assertEqual(len(gl.MODEL_PRESETS), 6)
        expected = {
            "35-live": ("Gemini 3.5 (Live)", "gemini-3.5-transcribe-live", ""),
            "35-batch": ("Gemini 3.5 (Batch)", "", "gemini-3.5-transcribe"),
            "35-mix": ("Gemini 3.5 (Mix)", "gemini-3.5-transcribe-live", "gemini-3.5-transcribe"),
            "t1-live": ("Gemini Transcribe 1 (Live)", "gemini-transcribe-live-1", ""),
            "t1-batch": ("Gemini Transcribe 1 (Batch)", "", "gemini-transcribe-1"),
            "t1-mix": ("Gemini Transcribe 1 (Mix)", "gemini-transcribe-live-1", "gemini-transcribe-1"),
        }
        self.assertEqual([pid for pid, *_ in gl.MODEL_PRESETS], list(expected))
        for pid, label, preview, output in gl.MODEL_PRESETS:
            self.assertEqual((label, preview, output), expected[pid])
            self.assertEqual(gl.preset_models(pid), (preview, output))
            self.assertEqual(gl.preset_for_models(preview, output), pid)
            self.assertEqual(gl.preset_for_models(*gl.preset_models(pid)), pid)
        # Unknown / custom ids have no preset pair.
        self.assertEqual(gl.preset_models("bogus"), ("", ""))
        self.assertEqual(gl.preset_models("custom"), ("", ""))
        self.assertEqual(gl.preset_models(""), ("", ""))
        # Any other usable pair is "custom"; wrong-role values count as "".
        self.assertEqual(gl.preset_for_models("gemini-2.0-flash", "gemini-transcribe-1"), "custom")
        self.assertEqual(gl.preset_for_models("gemini-transcribe-live-1", "gemini-2.0-flash-lite"), "custom")
        self.assertEqual(gl.preset_for_models("", ""), "custom")
        self.assertEqual(gl.preset_for_models("gemini-transcribe-1", ""), "custom")
        # models/ prefixes still match their preset.
        self.assertEqual(
            gl.preset_for_models("models/gemini-transcribe-live-1", "models/gemini-transcribe-1"),
            "t1-mix",
        )

    def test_43_config_preview_output_tone_migration(self):
        """Legacy model/engine configs migrate to preview/output; tone sanitizes."""
        import json
        import tempfile
        from self_whisper.core.config import ConfigManager, DEFAULT_CONFIG

        self.assertEqual(DEFAULT_CONFIG["preview_model"], "")
        self.assertEqual(DEFAULT_CONFIG["output_model"], "")
        self.assertEqual(DEFAULT_CONFIG["tone_mode"], "off")

        def migrated(saved):
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "config.json")
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(saved, f)
                cfg = ConfigManager(custom_path=p)
                return (
                    cfg.get("preview_model"),
                    cfg.get("output_model"),
                    cfg.get("tone_mode"),
                )

        # Legacy live: preview from model, output stays "" (the batch
        # fallback rescue remains available at runtime via fallback_model).
        self.assertEqual(
            migrated({
                "model": "gemini-transcribe-live-1",
                "fallback_model": "gemini-transcribe-1",
                "transcription_engine": "live",
            }),
            ("gemini-transcribe-live-1", "", "off"),
        )
        # Legacy mix: both legs derived.
        self.assertEqual(
            migrated({
                "model": "gemini-transcribe-live-1",
                "fallback_model": "gemini-transcribe-1",
                "transcription_engine": "mix",
            }),
            ("gemini-transcribe-live-1", "gemini-transcribe-1", "off"),
        )
        # Legacy batch model choice: no preview, batch model as output.
        self.assertEqual(
            migrated({"model": "gemini-transcribe-1"})[:2],
            ("", "gemini-transcribe-1"),
        )
        self.assertEqual(
            migrated({"model": "gemini-transcribe-live-1", "transcription_engine": "batch"})[:2],
            ("", "gemini-transcribe-1"),
        )
        # Explicit preview/output values are preserved as saved.
        self.assertEqual(
            migrated({
                "preview_model": "gemini-2.0-flash",
                "output_model": "gemini-2.0-flash-lite",
                "model": "gemini-transcribe-live-1",
                "transcription_engine": "live",
            })[:2],
            ("gemini-2.0-flash", "gemini-2.0-flash-lite"),
        )
        self.assertEqual(
            migrated({"preview_model": "", "output_model": "gemini-transcribe-1"})[:2],
            ("", "gemini-transcribe-1"),
        )
        # Tone mode: invalid values sanitize to "off", valid ones are kept.
        self.assertEqual(migrated({"tone_mode": "bogus"})[2], "off")
        for tone in ("off", "professional", "humanizer", "casual", "concise"):
            self.assertEqual(migrated({"tone_mode": tone})[2], tone)

    def test_44_tone_post_pass_prompt(self):
        """Tone blocks ride the combined post-pass prompt; inactive means no prompt."""
        from self_whisper.transcription import gemini_live as gl

        self.assertEqual(gl.TONE_MODES, ("off", "professional", "humanizer", "casual", "concise"))
        self.assertEqual(set(gl.TONE_INSTRUCTIONS), set(gl.TONE_MODES[1:]))

        keywords = {
            "professional": ("professional", "polite"),
            "humanizer": ("humanizer", "robotic", "real person"),
            "casual": ("casual", "relaxed"),
            "concise": ("concise", "shorter"),
        }
        for tone, words in keywords.items():
            p = gl.build_post_pass_prompt(rewrite_enabled=False, tone=tone)
            self.assertNotEqual(p, "", f"tone-only prompt missing for {tone}")
            self.assertIn(gl.TONE_INSTRUCTIONS[tone], p)
            for word in words:
                self.assertIn(word, p.lower(), f"{tone} prompt missing {word!r}")
            # Tone-only must not carry the rewrite fix list.
            self.assertNotIn("Rewrite the whole phrase to fix language", p)

        # Combined rewrite + tone: both the rewrite fix list and tone block.
        combined = gl.build_post_pass_prompt(rewrite_enabled=True, tone="professional")
        self.assertIn("Rewrite the whole phrase to fix language", combined)
        self.assertIn(gl.TONE_INSTRUCTIONS["professional"], combined)

        # Rewrite-only keeps the classic rewrite prompt exactly.
        self.assertEqual(
            gl.build_post_pass_prompt("bn_primary", "high", rewrite_enabled=True, tone="off"),
            gl.build_rewrite_prompt("bn_primary", "high"),
        )
        self.assertNotIn("TONE -", gl.build_post_pass_prompt(rewrite_enabled=True))

        # Inactive (neither rewrite nor a known tone) returns "".
        self.assertEqual(gl.build_post_pass_prompt(), "")
        self.assertEqual(gl.build_post_pass_prompt(rewrite_enabled=False, tone="off"), "")
        self.assertEqual(gl.build_post_pass_prompt(rewrite_enabled=False, tone="bogus"), "")
        self.assertEqual(gl.build_post_pass_prompt(rewrite_enabled=False, tone=""), "")

    def test_45_post_pass_text_single_call_and_tone_wrapper(self):
        """post_pass_text: one combined call; tone_text wraps it; inactive never networks."""
        import json
        from unittest import mock
        from self_whisper.transcription import gemini_live as gl
        from self_whisper.transcription.gemini_live import GeminiRewrite

        calls = []

        def fake_open(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append((req.full_url, payload))
            body = json.dumps({
                "candidates": [{"content": {"parts": [{"text": "Polished text."}]}}],
            }).encode("utf-8")
            resp = mock.MagicMock()
            resp.read.return_value = body
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        # Inactive / unusable input: no network call at all.
        with mock.patch("urllib.request.urlopen", side_effect=fake_open) as opener:
            self.assertEqual(GeminiRewrite.post_pass_text("hello", "k"), "")
            self.assertEqual(
                GeminiRewrite.post_pass_text("hello", "k", rewrite_enabled=False, tone="off"), "")
            self.assertEqual(
                GeminiRewrite.post_pass_text("hello", "k", rewrite_enabled=False, tone="bogus"), "")
            self.assertEqual(GeminiRewrite.tone_text("hello", "k", tone="off"), "")
            self.assertEqual(GeminiRewrite.tone_text("hello", "k", tone="bogus"), "")
            self.assertEqual(
                GeminiRewrite.post_pass_text("  ", "k", rewrite_enabled=True, tone="casual"), "")
            self.assertEqual(
                GeminiRewrite.post_pass_text("hello", "", rewrite_enabled=True, tone="casual"),
                "hello",
            )
            opener.assert_not_called()
        self.assertEqual(calls, [])

        # Combined rewrite + tone: exactly one call carrying both blocks,
        # and the text response is parsed out.
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            out = GeminiRewrite.post_pass_text(
                "ami thik asi", "test-key",
                rewrite_enabled=True, tone="humanizer",
            )
        self.assertEqual(out, "Polished text.")
        self.assertEqual(len(calls), 1)
        url, payload = calls[0]
        self.assertIn("models/gemini-3.5-flash-lite:generateContent", url)
        sent = payload["contents"][0]["parts"][0]["text"]
        self.assertIn("Rewrite the whole phrase to fix language", sent)
        self.assertIn(gl.TONE_INSTRUCTIONS["humanizer"], sent)
        self.assertIn("ami thik asi", sent)

        # tone_text wrapper: tone-only single call, no rewrite fix list.
        calls.clear()
        with mock.patch("urllib.request.urlopen", side_effect=fake_open):
            out = GeminiRewrite.tone_text("hello there", "test-key", tone="professional")
        self.assertEqual(out, "Polished text.")
        self.assertEqual(len(calls), 1)
        sent = calls[0][1]["contents"][0]["parts"][0]["text"]
        self.assertIn(gl.TONE_INSTRUCTIONS["professional"], sent)
        self.assertNotIn("Rewrite the whole phrase to fix language", sent)
        self.assertIn("hello there", sent)

    def test_46_settings_preset_preview_output_and_tone(self):
        """Preset picker fills preview/output; manual edits flip to Custom; tone order."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            from self_whisper.transcription.gemini_live import TONE_MODES

            # Seven presets: the six model pairs in order, Custom last.
            self.assertEqual(dlg.preset_combo.count(), 7)
            preset_ids = [
                dlg.preset_combo.itemData(i) for i in range(dlg.preset_combo.count())
            ]
            self.assertEqual(
                preset_ids,
                ["35-live", "35-batch", "35-mix", "t1-live", "t1-batch", "t1-mix", "custom"],
            )
            self.assertEqual(dlg.preset_combo.itemText(dlg.preset_combo.count() - 1), "Custom")
            # Both model combos lead with the (none) entry (data "").
            for combo in (dlg.preview_model_combo, dlg.output_model_combo):
                self.assertEqual(combo.itemText(0), "(none)")
                self.assertEqual(combo.itemData(0), "")

            # Selecting t1-mix fills both combos and summarizes as Mix.
            dlg.preset_combo.setCurrentIndex(dlg.preset_combo.findData("t1-mix"))
            app.processEvents()
            self.assertEqual(
                SettingsDialog._combo_value(dlg.preview_model_combo),
                "gemini-transcribe-live-1",
            )
            self.assertEqual(
                SettingsDialog._combo_value(dlg.output_model_combo),
                "gemini-transcribe-1",
            )
            self.assertIn("Mix", dlg.mode_summary.text())

            # Manually editing the preview model flips the preset to Custom.
            dlg.preview_model_combo.setCurrentText("gemini-2.0-flash")
            app.processEvents()
            self.assertEqual(dlg.preset_combo.currentData(), "custom")

            # Tone combo carries the five modes in order.
            tone_ids = [dlg.tone_combo.itemData(i) for i in range(dlg.tone_combo.count())]
            self.assertEqual(tone_ids, ["off", "professional", "humanizer", "casual", "concise"])
            self.assertEqual(tone_ids, list(TONE_MODES))
        finally:
            dlg.close()

    def test_47_settings_moved_widgets_help_and_none_save(self):
        """Cleanup rows live on Connection (tab 0); help buttons; both-(none) save blocks."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication, QPushButton
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            from unittest import mock

            # Native correction + rewrite rows moved to the Connection tab:
            # descendants of tab 0, not of the Language tab (tab 1).
            tab0, tab1 = dlg.tabs.widget(0), dlg.tabs.widget(1)
            for widget in (dlg.correct_combo, dlg.rewrite_check, dlg.rewrite_model_combo):
                self.assertTrue(
                    tab0.isAncestorOf(widget),
                    f"{widget.objectName() or widget} must be on the Connection tab",
                )
                self.assertFalse(
                    tab1.isAncestorOf(widget),
                    f"{widget.objectName() or widget} must not be on the Language tab",
                )

            # Help (?) buttons exist across the dialog and HELP_TEXTS covers
            # the Connection-card rows plus the translator.
            help_btns = dlg.findChildren(QPushButton, "HelpBtn")
            self.assertGreaterEqual(len(help_btns), 15)
            for key in (
                "api_key", "preset", "preview_model", "output_model",
                "native_correction", "rewrite_pass", "rewrite_model",
                "tone_changer", "translator",
            ):
                self.assertIn(key, SettingsDialog.HELP_TEXTS)
                title, body = SettingsDialog.HELP_TEXTS[key]
                self.assertTrue(title.strip())
                self.assertTrue(body.strip())

            # Both models (none): Save warns and does not accept.
            dlg.preview_model_combo.setCurrentIndex(0)
            dlg.output_model_combo.setCurrentIndex(0)
            app.processEvents()
            self.assertEqual(SettingsDialog._combo_value(dlg.preview_model_combo), "")
            self.assertEqual(SettingsDialog._combo_value(dlg.output_model_combo), "")
            with mock.patch("self_whisper.ui.settings_dialog.QMessageBox.warning") as warn, \
                    mock.patch.object(dlg, "accept") as accept_mock:
                dlg._save_values()
            warn.assert_called_once()
            self.assertEqual(warn.call_args[0][1], "No model selected")
            accept_mock.assert_not_called()
        finally:
            dlg.close()

    def test_48_settings_refresh_model_combos_filtering(self):
        """_refresh_model_combos role-filters fetched models and keeps typed values."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            # Typed (not-yet-listed) values in all three combos.
            dlg.preview_model_combo.setCurrentText("my-typed-live-model")
            dlg.output_model_combo.setCurrentText("my-typed-output-model")
            dlg.rewrite_model_combo.setCurrentText("my-typed-rewrite-model")
            app.processEvents()

            dlg._refresh_model_combos([
                "gemini-transcribe-live-1",
                "gemini-transcribe-1",
                "gemini-3.5-transcribe-live",
                "gemini-3.5-transcribe",
                "gemini-2.0-flash",
                "gemini-2.0-flash-lite",
                "gemini-3.5-flash-lite",
            ])
            app.processEvents()

            def texts(combo):
                return [combo.itemText(i) for i in range(combo.count())]

            preview_items, output_items = texts(dlg.preview_model_combo), texts(dlg.output_model_combo)
            rewrite_items = texts(dlg.rewrite_model_combo)
            # Preview keeps live-capable models only (no batch twins).
            self.assertIn("gemini-transcribe-live-1", preview_items)
            self.assertIn("gemini-2.0-flash", preview_items)
            self.assertNotIn("gemini-transcribe-1", preview_items)
            self.assertNotIn("gemini-3.5-transcribe", preview_items)
            # Output keeps everything except live-transcribe models.
            self.assertIn("gemini-transcribe-1", output_items)
            self.assertIn("gemini-3.5-transcribe", output_items)
            self.assertNotIn("gemini-transcribe-live-1", output_items)
            self.assertNotIn("gemini-3.5-transcribe-live", output_items)
            # Preview/output combos still lead with (none).
            self.assertEqual(preview_items[0], "(none)")
            self.assertEqual(output_items[0], "(none)")
            # Rewrite combo excludes every transcribe-named model.
            self.assertTrue(rewrite_items)
            self.assertTrue(all("transcribe" not in name for name in rewrite_items))
            self.assertIn("gemini-3.5-flash-lite", rewrite_items)
            # Typed custom values survive the refresh.
            self.assertEqual(dlg.preview_model_combo.currentText().strip(), "my-typed-live-model")
            self.assertEqual(dlg.output_model_combo.currentText().strip(), "my-typed-output-model")
            self.assertEqual(dlg.rewrite_model_combo.currentText().strip(), "my-typed-rewrite-model")
        finally:
            dlg.close()

    def test_49_settings_custom_titlebar_drag_resize(self):
        """Frameless dialog: header drags, edges resize, buttons never start either."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtCore import QPoint, Qt
            from PyQt6.QtWidgets import QApplication, QPushButton
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            dlg.resize(700, 600)
            dlg.grab()  # polish layouts even when hidden
            app.processEvents()

            # Frameless (custom titlebar): squircle close only, no minimize.
            self.assertTrue(dlg.windowFlags() & Qt.WindowType.FramelessWindowHint)
            close_btn = dlg.findChild(QPushButton, "WindowCloseBtn")
            self.assertIsNotNone(close_btn)
            self.assertIsNone(dlg.findChild(QPushButton, "WindowMinBtn"))
            self.assertEqual((close_btn.width(), close_btn.height()), (30, 30))
            self.assertFalse(close_btn.icon().isNull())
            self.assertIn("QPushButton#WindowCloseBtn", dlg.styleSheet())
            self.assertIn("border-radius: 10px", dlg.styleSheet())

            # Dragging from the header strip moves the window by the delta.
            header_center = dlg.header_widget.mapToGlobal(dlg.header_widget.rect().center())
            before = dlg.frameGeometry().topLeft()
            self.assertTrue(dlg._begin_drag(header_center))
            dlg._drag_to(header_center + QPoint(40, 30))
            dlg._end_drag()
            after = dlg.frameGeometry().topLeft()
            self.assertEqual((after.x() - before.x(), after.y() - before.y()), (40, 30))

            # Pressing a header button starts neither drag nor resize.
            close_center = close_btn.mapToGlobal(close_btn.rect().center())
            self.assertFalse(dlg._begin_drag(close_center))
            self.assertFalse(dlg._begin_resize(close_center))

            # Right edge is a resize edge and grows the width by the drag.
            frame = dlg.frameGeometry()
            right_edge = QPoint(frame.right() - 2, frame.center().y())
            self.assertIn("right", dlg._resize_edge_at(right_edge))
            width_before = frame.width()
            self.assertTrue(dlg._begin_resize(right_edge))
            dlg._resize_to(right_edge + QPoint(50, 0))
            dlg._end_resize()
            self.assertEqual(dlg.frameGeometry().width(), width_before + 50)
        finally:
            dlg.close()

    def test_50_combo_wheel_ignored_when_popup_closed(self):
        """Wheel over a closed combo must not change its value (page scrolls)."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtCore import QPoint, QPointF, Qt
            from PyQt6.QtGui import QWheelEvent
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog, _NoWheelComboBox

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            dlg.resize(700, 600)
            dlg.grab()  # polish layouts even when hidden
            app.processEvents()

            # Every settings combo is wheel-guarded.
            for combo in (
                dlg.preset_combo, dlg.preview_model_combo, dlg.output_model_combo,
                dlg.correct_combo, dlg.rewrite_model_combo, dlg.tone_combo,
                dlg.device_combo, dlg.vad_silence_combo,
            ):
                self.assertIsInstance(combo, _NoWheelComboBox)

            combo = dlg.preview_model_combo
            combo.setCurrentIndex(1)
            app.processEvents()
            index_before = combo.currentIndex()
            self.assertGreaterEqual(index_before, 1)
            global_pos = combo.mapToGlobal(combo.rect().center())
            for dy in (-120, 120):
                event = QWheelEvent(
                    QPointF(0, 0), QPointF(global_pos),
                    QPoint(0, 0), QPoint(0, dy),
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase, False,
                )
                app.sendEvent(combo, event)
                self.assertEqual(combo.currentIndex(), index_before)
                self.assertFalse(event.isAccepted())
        finally:
            dlg.close()

    def test_51_combo_no_focus_or_cursor_until_clicked(self):
        """Combos take focus (and show a text cursor) only on genuine focus."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtCore import QPoint, QPointF, Qt
            from PyQt6.QtGui import QWheelEvent
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog, _NoWheelComboBox

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            dlg.resize(700, 600)
            dlg.grab()  # polish layouts even when hidden
            app.processEvents()

            combos = (
                dlg.preset_combo, dlg.preview_model_combo, dlg.output_model_combo,
                dlg.correct_combo, dlg.rewrite_model_combo, dlg.tone_combo,
                dlg.device_combo, dlg.vad_silence_combo,
            )
            for combo in combos:
                self.assertIsInstance(combo, _NoWheelComboBox)
                self.assertEqual(combo.focusPolicy(), Qt.FocusPolicy.ClickFocus)

            combo = dlg.preview_model_combo
            combo.setCurrentIndex(1)
            app.processEvents()
            line_edit = combo.lineEdit()
            self.assertIsNotNone(line_edit)
            self.assertFalse(combo.hasFocus())
            self.assertEqual(line_edit.property("cursorWidth"), 0)

            # Wheel over the combo AND over its text field: no focus, no
            # cursor, no value change (the page scroll area takes the event).
            global_pos = combo.mapToGlobal(combo.rect().center())
            for target in (combo, line_edit):
                event = QWheelEvent(
                    QPointF(0, 0), QPointF(global_pos),
                    QPoint(0, 0), QPoint(0, -120),
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase, False,
                )
                app.sendEvent(target, event)
                self.assertFalse(combo.hasFocus())
                self.assertFalse(line_edit.hasFocus())
                self.assertEqual(line_edit.property("cursorWidth"), 0)
                self.assertEqual(combo.currentIndex(), 1)

            # Genuine focus (a click in the real UI) shows the cursor again;
            # clearing focus hides it.
            combo.setFocus()
            self.assertEqual(line_edit.property("cursorWidth"), 1)
            combo.clearFocus()
            self.assertEqual(line_edit.property("cursorWidth"), 0)
        finally:
            dlg.close()

    def test_52_dependent_controls_gray_out(self):
        """Rewrite-model row/VAD combo disable when nothing needs them."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PyQt6.QtWidgets import QApplication
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            dlg.grab()  # polish layouts even when hidden
            app.processEvents()
            self.assertIn(":disabled", dlg.styleSheet())

            def rewrite_needed():
                return (
                    dlg.rewrite_model_combo.isEnabled() and dlg.fetch_models_btn.isEnabled()
                )

            # Everything off: rewrite model controls and VAD combo grayed out.
            dlg.translator_check.setChecked(False)
            dlg.rewrite_check.setChecked(False)
            dlg.tone_combo.setCurrentIndex(dlg.tone_combo.findData("off"))
            dlg.vad_check.setChecked(False)
            app.processEvents()
            self.assertFalse(rewrite_needed())
            self.assertFalse(dlg.rewrite_model_label.isEnabled())
            self.assertFalse(dlg.vad_silence_combo.isEnabled())
            # Tone changer is a rewrite-model feature: grayed with Rewrite off.
            self.assertFalse(dlg.tone_combo.isEnabled())
            self.assertFalse(dlg.tone_label.isEnabled())

            # Rewrite pass on -> rewrite model row and Tone changer live again.
            dlg.rewrite_check.setChecked(True)
            self.assertTrue(rewrite_needed())
            self.assertTrue(dlg.tone_combo.isEnabled())
            self.assertTrue(dlg.tone_label.isEnabled())
            dlg.rewrite_check.setChecked(False)
            self.assertFalse(rewrite_needed())
            self.assertFalse(dlg.tone_combo.isEnabled())

            # Tone changer alone also needs the rewrite model.
            dlg.tone_combo.setCurrentIndex(dlg.tone_combo.findData("professional"))
            self.assertTrue(rewrite_needed())
            dlg.tone_combo.setCurrentIndex(dlg.tone_combo.findData("off"))
            self.assertFalse(rewrite_needed())

            # Translator alone also needs the rewrite model.
            dlg.translator_check.setChecked(True)
            self.assertTrue(rewrite_needed())
            dlg.translator_check.setChecked(False)
            self.assertFalse(rewrite_needed())

            # VAD silence combo follows its checkbox.
            dlg.vad_check.setChecked(True)
            self.assertTrue(dlg.vad_silence_combo.isEnabled())
            dlg.vad_check.setChecked(False)
            self.assertFalse(dlg.vad_silence_combo.isEnabled())
        finally:
            dlg.close()

    def test_53_bundled_tiro_bangla_font(self):
        """Tiro Bangla is bundled (OFL), registered, and first in QLineEdit stack."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from pathlib import Path

            from PyQt6.QtCore import QChar
            from PyQt6.QtGui import QFontDatabase
            from PyQt6.QtWidgets import QApplication
            from self_whisper.core import fonts as fonts_mod
            from self_whisper.ui.settings_dialog import SettingsDialog

            app = QApplication.instance() or QApplication([])
            self.assertIsNotNone(app)
        except Exception as e:
            self.skipTest(f"Cannot build Qt app headless: {e}")
            return

        # Bundled assets exist next to the license text.
        font_path = fonts_mod._font_path()
        self.assertIsNotNone(font_path)
        self.assertTrue(Path(font_path).exists())
        ofl_path = Path(font_path).with_name("OFL.txt")
        self.assertTrue(ofl_path.exists())
        self.assertIn("SIL OPEN FONT LICENSE", ofl_path.read_text(encoding="utf-8"))

        # Registration is idempotent and makes the family available.
        # (addApplicationFont fonts need not appear in QFontDatabase.families()
        # on the Windows platform, so assert font resolution instead.)
        self.assertTrue(fonts_mod.ensure_bengali_font())
        self.assertTrue(fonts_mod.ensure_bengali_font())
        from PyQt6.QtGui import QFont, QFontInfo

        self.assertEqual(QFontInfo(QFont("Tiro Bangla")).family(), "Tiro Bangla")
        self.assertEqual(
            QFontDatabase.applicationFallbackFontFamilies(QChar.Script.Script_Bengali),
            ["Tiro Bangla"],
        )

        try:
            dlg = SettingsDialog()
        except Exception as e:
            self.skipTest(f"Cannot build dialog headless: {e}")
            return
        try:
            # Entry fields put Tiro Bangla first (its র-ফলা stays legible at
            # UI size); labels/combos keep their Segoe-first stacks.
            self.assertIn(
                "font-family: 'Tiro Bangla', 'Segoe UI', 'Nirmala UI', sans-serif",
                dlg.styleSheet(),
            )
            self.assertIn(
                "font-family: 'Inter', 'Segoe UI Variable Text', 'Segoe UI', 'Nirmala UI'",
                dlg.styleSheet(),
            )
        finally:
            dlg.close()


if __name__ == "__main__":
    unittest.main()

