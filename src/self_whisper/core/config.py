"""
Self-Whisper Configuration Manager
Handles persistence and retrieval of application settings, API keys, hotkeys, and preferences.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULT_CONFIG: Dict[str, Any] = {
    # Google AI Studio API Settings
    "api_key": os.environ.get("GEMINI_API_KEY", os.environ.get("GOOGLE_API_KEY", "")),
    # gemini-transcribe-live-1 streams over the Live API (real-time typing).
    # gemini-transcribe-1 is its non-streaming twin: no live typing, the clip
    # is transcribed in one REST call when you stop (also the WS fallback).
    "model": "gemini-transcribe-live-1",
    "fallback_model": "gemini-transcribe-1",
    # Transcription engine: "live" (stream + type as you speak; that text is
    # final), "batch" (record first, transcribe whole clip on stop, no live
    # typing), or "mix" (live preview while speaking — dimmed in the preview
    # bubble — then the batch transcript replaces it on stop). Resolved
    # against `model`/`fallback_model` by resolve_transcription_plan().
    "transcription_engine": "live",
    # Explicit Preview (live) / Output (batch) models selected in Settings;
    # "" = none for that stage. Migrated from model/fallback_model/engine
    # in load() for configs saved before these keys existed.
    "preview_model": "",   # live/preview model, "" = none
    "output_model": "",    # batch/output model, "" = none
    # Rewrite-model tone pass: off|professional|humanizer|casual|concise
    "tone_mode": "off",

    # Language & Auto-Correction
    # Options: "bn_primary" (Bangla primary + English), "bn_only", "en_only", "auto"
    "language_mode": "bn_primary",
    # Options: "high" (Fix grammar, stutters, and punctuate), "normal" (Clean & punctuate), "verbatim"
    "correction_level": "high",
    # Post-dictation full-phrase rewrite (second AI pass over the finalized
    # text to fix language/script issues across the whole sentence).
    "rewrite_enabled": False,
    "rewrite_model": "gemini-3.5-flash-lite",
    "custom_vocabulary": "",  # Comma-separated domain terms, names, or jargon

    # Translator ("Use Rewrite model also for translation"): input speech is
    # always treated as Bangla+English mixed. Off = explicit transcription in
    # the selected language/script (transliteration, no meaning change).
    # On = the Rewrite model also translates the whole phrase's meaning
    # (text REST after dictation ends). Only single-language targets work
    # ("bn_only" -> Bangla, "en_only" -> English); mixed modes ("bn_primary",
    # "auto") skip translation.
    "translator_enabled": False,

    # Hotkeys
    # Modes: "toggle" or "push_to_talk"
    "hotkey_mode": "toggle",
    "hotkey_toggle": "<ctrl>+<shift>+<space>",
    "hotkey_push_to_talk": "<f8>",
    "sound_effects_enabled": True,
    "launch_at_startup": False,

    # Text Injection
    # Options: "typewriter" (Real-time live typing with in-place diff editing), "smart_paste"
    "injection_mode": "typewriter",
    "restore_clipboard_delay_ms": 100,

    # Audio Settings
    "input_device_index": None,  # None means system default
    "sample_rate": 16000,
    "chunk_duration_ms": 100,    # 100ms chunks for real-time streaming

    # Voice Activity Detection (auto-stop on silence)
    "vad_enabled": False,        # When True, dictation ends automatically after silence
    "vad_silence_ms": 1800,      # Silence duration that triggers auto-stop
    "vad_threshold": 0.08,       # Normalized mic level (0-1) counted as speech

    # UI Preferences
    "hud_always_on_top": True,
    "hud_opacity": 0.96,
    "hud_x": None,
    "hud_y": None,
    "auto_hide_hud": False,      # If True, HUD only shows while recording, hides when stopped
    "show_preview_text": True,   # Show live transcript preview bubble above floating HUD
    "auto_hide_delay_s": 5.0,
}


class ConfigManager:
    def __init__(self, custom_path: str = None):
        if custom_path:
            self.config_file = Path(custom_path)
        else:
            # Store in user's home .self_whisper directory for persistent settings
            app_dir = Path(os.path.expanduser("~")) / ".self_whisper"
            app_dir.mkdir(parents=True, exist_ok=True)
            self.config_file = app_dir / "config.json"

        self.config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        """Loads configuration from JSON file if present."""
        if self.config_file.exists():
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    self.config.update(saved)
                    # Sanitize any legacy hotkey string
                    if self.config.get("hotkey_toggle") == "<ctrl>+<shift>+space":
                        self.config["hotkey_toggle"] = "<ctrl>+<shift>+<space>"
                    # Drop removed Translator Model switches (live engine retired;
                    # translation is Rewrite-model only now).
                    self.config.pop("translator_engine", None)
                    self.config.pop("translator_use_live", None)
                    # Upgrade the Dec 2026 Transcribe 1 releases (documented
                    # drop-in replacements for the 3.5 Transcribe models).
                    if self.config.get("model") == "gemini-3.5-transcribe-live":
                        self.config["model"] = "gemini-transcribe-live-1"
                    elif self.config.get("model") == "gemini-3.5-transcribe":
                        self.config["model"] = "gemini-transcribe-1"
                    if self.config.get("fallback_model") in (
                        "gemini-2.0-flash",
                        "gemini-3.5-transcribe-live",
                        "gemini-3.5-transcribe",
                    ):
                        self.config["fallback_model"] = "gemini-transcribe-1"
                    # Engine migration: configs saved before the engine
                    # setting existed keep behaving as their model choice
                    # dictated (batch model -> batch engine, else live).
                    # Keyed off the SAVED dict: the merged config already
                    # holds the "live" default, which must not mask a
                    # saved batch-model choice.
                    saved_engine = saved.get("transcription_engine") if isinstance(saved, dict) else None
                    engine = str(saved_engine or "").strip().lower()
                    if engine not in ("live", "batch", "mix"):
                        engine = (
                            "batch"
                            if self.config.get("model") in ("gemini-transcribe-1", "gemini-3.5-transcribe")
                            else "live"
                        )
                        self.config["transcription_engine"] = engine
                    # Preview/output migration: configs saved before the
                    # explicit Preview/Output model keys existed derive them
                    # from the (already migrated) engine + model/fallback.
                    # Keyed off the SAVED dict, like the engine migration
                    # above: the merged config already holds "" defaults,
                    # which must not mask a saved choice (and a saved value
                    # for one key must be kept when only the other is derived).
                    # For legacy engine=="live" the derived output_model is
                    # "" (NOT the batch/fallback model): storing the fallback
                    # as output would make the preview+output resolver treat
                    # legacy Live users as Mix. The live empty-stream fallback
                    # remains available at runtime via fallback_model.
                    saved_dict = saved if isinstance(saved, dict) else {}
                    for _key in ("preview_model", "output_model"):
                        if _key in saved_dict:
                            self.config[_key] = str(saved_dict.get(_key) or "").strip()
                    if "preview_model" not in saved_dict or "output_model" not in saved_dict:
                        _engine = str(self.config.get("transcription_engine") or "").strip().lower()
                        _model = self.config.get("model") or ""
                        _fallback = self.config.get("fallback_model") or ""
                        try:
                            from self_whisper.transcription.gemini_live import resolve_transcription_plan

                            _plan_engine, _live_model, _batch_model = resolve_transcription_plan(
                                _engine, _model, _fallback
                            )
                            _derived_preview = _live_model if _plan_engine in ("live", "mix") else ""
                            _derived_output = _batch_model if _engine in ("batch", "mix") else ""
                        except Exception:
                            _derived_preview = _model if _engine != "batch" else ""
                            _derived_output = _fallback if _engine in ("batch", "mix") else ""
                        if "preview_model" not in saved_dict:
                            self.config["preview_model"] = str(_derived_preview or "").strip()
                        if "output_model" not in saved_dict:
                            self.config["output_model"] = str(_derived_output or "").strip()
                    # Tone-mode sanitization (merged config, regardless of
                    # whether the saved dict carried the key).
                    if self.config.get("tone_mode") not in (
                        "off", "professional", "humanizer", "casual", "concise"
                    ):
                        self.config["tone_mode"] = "off"
            except Exception as e:
                print(f"[ConfigManager] Warning: Error loading config file: {e}")
        return self.config

    def save(self) -> bool:
        """Saves current configuration to JSON file."""
        try:
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"[ConfigManager] Error saving config file: {e}")
            return False

    def get(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)

    def set(self, key: str, value: Any, auto_save: bool = True) -> None:
        self.config[key] = value
        if auto_save:
            self.save()

    def update(self, updates: Dict[str, Any], auto_save: bool = True) -> None:
        self.config.update(updates)
        if auto_save:
            self.save()


# Global config singleton
config = ConfigManager()
