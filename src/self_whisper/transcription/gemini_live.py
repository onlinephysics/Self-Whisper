"""
Self-Whisper Gemini Live Client
Manages real-time bidirectional streaming over WebSockets to Google AI Studio Live API
(gemini-transcribe-live-1 by default; gemini-3.5-transcribe-live and the
conversational gemini-2.0-flash remain selectable), plus the non-streaming
gemini-transcribe-1 batch model used as the REST fallback / record-then-
transcribe engine.
Enforces Bangla-first multilingual transcription, auto-correction, and intelligent punctuation.
"""

import asyncio
import base64
import json
import threading
import time
import urllib.request
import urllib.error
import wave
import io
from typing import Callable, Optional, Union

# Language-specific instruction blocks. The critical fix for "Hindi leak":
# Bengali and Hindi phonetics overlap, so without an explicit negative
# constraint the model often emits Devanagari for Bangla speech (especially on
# short/noisy clips). Every mode below therefore FORBIDS Devanagari.
LANGUAGE_INSTRUCTIONS = {
    "bn_primary": (
        "LANGUAGE & SCRIPT RULES (Bangla primary + English):\n"
        "1. Primary language is Bangla (বাংলা), with frequent English code-switching ('Banglish').\n"
        "2. Transcribe Bangla speech ONLY in Bengali script (Unicode U+0980–U+09FF, বাংলা লিপি).\n"
        "3. Transcribe English speech and common loanwords (e.g. WhatsApp, Discord, Meeting, Office, Link, File) ONLY in Latin letters (A-Z).\n"
        "4. Seamlessly blend Bangla and English in mixed sentences (e.g. 'আমি কালকে Discord এ কথা বলব।').\n"
        "5. CRITICAL — NEVER output Hindi. NEVER output Devanagari script (Unicode U+0900–U+097F, e.g. ह म न क र आ ई उ ए ओ). "
        "Bengali and Hindi sound similar: when in doubt, ALWAYS choose Bengali script, never Devanagari. "
        "If the audio is ambiguous, prefer Bangla. NEVER transliterate Bangla words into Devanagari.\n"
        "6. NEVER output Urdu/Arabic script either. Allowed scripts: Bengali + Latin ONLY."
    ),
    "bn_only": (
        "LANGUAGE & SCRIPT RULES (Bangla ONLY):\n"
        "1. Output ONLY Bangla in Bengali script (Unicode U+0980–U+09FF, বাংলা লিপি).\n"
        "2. Transliterate any English loanwords into Bengali phonetics (e.g. 'Discord' -> 'ডিসকর্ড').\n"
        "3. CRITICAL — NEVER output Hindi. NEVER output Devanagari script (U+0900–U+097F). "
        "Bengali and Hindi sound similar: when in doubt, ALWAYS choose Bengali script. "
        "NEVER output Latin/English sentences and NEVER output Urdu/Arabic script."
    ),
    "en_only": (
        "LANGUAGE & SCRIPT RULES (English ONLY):\n"
        "1. Output ONLY English in Latin letters (A-Z, a-z).\n"
        "2. If the speaker uses a Bangla word, write its English transliteration/translation in Latin letters.\n"
        "3. CRITICAL — NEVER output Bengali script (U+0980–U+09FF) and NEVER output Hindi/Devanagari script (U+0900–U+097F). "
        "Latin script ONLY."
    ),
    "auto": (
        "LANGUAGE & SCRIPT RULES (Auto-detect Bangla vs English):\n"
        "1. Detect the spoken language per utterance: Bangla -> Bengali script (U+0980–U+09FF), English -> Latin letters.\n"
        "2. For mixed Bangla+English sentences, blend scripts word-by-word like 'আমি কালকে Discord এ কথা বলব।'.\n"
        "3. CRITICAL — NEVER output Hindi. NEVER output Devanagari script (U+0900–U+097F). "
        "Bengali and Hindi sound similar: when in doubt between Bengali and Hindi, ALWAYS choose Bengali. "
        "Allowed scripts: Bengali + Latin ONLY. NEVER Urdu/Arabic script."
    ),
}

CORRECTION_INSTRUCTIONS = {
    "high": (
        "AUTO-CORRECTION & FORMATTING:\n"
        "1. Fix minor speech stutters, false starts, and filler sounds (uh, um, মানে, ইত্যাদি).\n"
        "2. Fix minor grammatical slips while preserving the speaker's true intent.\n"
        "3. Apply natural punctuation: Bangla daari '।' for Bengali sentences, periods '.' for English sentences, and commas or question marks '?' where appropriate."
    ),
    "normal": (
        "AUTO-CORRECTION & FORMATTING:\n"
        "Transcribe in Bangla (বাংলা) and English per the language rules above. "
        "Apply correct punctuation (Bangla '।', English periods, commas, and question marks). "
        "Light cleanup only; do not rephrase."
    ),
    "verbatim": (
        "AUTO-CORRECTION & FORMATTING:\n"
        "Transcribe every spoken word exactly as uttered, following the language/script rules above. "
        "Do not alter words, do not rephrase, do not add punctuation beyond what was spoken."
    ),
}

STRICT_OUTPUT_SUFFIX = (
    "STRICT OUTPUT CONSTRAINT:\n"
    "Output ONLY the finalized transcribed text. Never add assistant chatter, conversational replies, or markdown blocks."
)


def parse_custom_vocabulary(custom_vocabulary: str = "") -> list:
    """Parses the comma/newline-separated custom-vocabulary setting into terms."""
    return [
        t.strip()
        for t in (custom_vocabulary or "").replace("\n", ",").split(",")
        if t.strip()
    ]


def _format_vocabulary_block(custom_vocabulary: str = "") -> str:
    """Formats optional custom vocabulary / proper-noun hints for prompts."""
    terms = parse_custom_vocabulary(custom_vocabulary)
    if not terms:
        return ""
    joined = ", ".join(terms[:100])
    return (
        "\n\nCUSTOM VOCABULARY & PROPER NOUNS:\n"
        f"Prefer these exact spellings and terms when phonetically matched: {joined}"
    )


# ---------------------------------------------------------------------------
# Model classification (Dec 2026 Gemini Transcribe 1 / Transcribe Live 1).
#
# The two new models are NOT interchangeable:
# - gemini-transcribe-live-1: Live API only (WebSocket BidiGenerateContent
#   streaming, interim + finalized transcripts). Drop-in replacement for
#   gemini-3.5-transcribe-live with the same setup schema.
# - gemini-transcribe-1: non-streaming only (generateContent / Interactions
#   API on a complete audio clip; up to 8 hours, custom vocabulary, SMART /
#   VERBATIM modes). Drop-in replacement for gemini-3.5-transcribe. It has
#   no Live API support, so selecting it means record-then-transcribe.
# Conversational models (gemini-2.0-flash etc.) also stream over the Live
# API in this app (via modelTurn parts), so they count as "live" here.
BATCH_TRANSCRIBE_MODELS = frozenset({
    "gemini-transcribe-1",
    "gemini-3.5-transcribe",
})

LIVE_TRANSCRIBE_MODELS = frozenset({
    "gemini-transcribe-live-1",
    "gemini-3.5-transcribe-live",
})


def clean_model_name(model: str = "") -> str:
    """Strips the optional 'models/' prefix and whitespace from a model id."""
    return (model or "").replace("models/", "").strip()


def is_batch_transcribe_model(model: str = "") -> bool:
    """True for non-streaming ASR models (gemini-transcribe-1 family)."""
    return clean_model_name(model) in BATCH_TRANSCRIBE_MODELS


def is_live_transcribe_model(model: str = "") -> bool:
    """True for streaming ASR models (gemini-transcribe-live-1 family)."""
    return clean_model_name(model) in LIVE_TRANSCRIBE_MODELS


def is_live_model(model: str = "") -> bool:
    """True if the model is driven over the Live API WebSocket in this app.

    Covers the transcribe-live family plus conversational live models such
    as gemini-2.0-flash (selected models stream; batch models do not).
    """
    clean = clean_model_name(model)
    if clean in BATCH_TRANSCRIBE_MODELS or "transcribe" in clean and clean not in LIVE_TRANSCRIBE_MODELS:
        return False
    return clean in LIVE_TRANSCRIBE_MODELS or clean.startswith("gemini-")


TRANSCRIPTION_ENGINES = ("live", "batch", "mix")


def resolve_transcription_plan(engine: str = "", model: str = "", fallback_model: str = ""):
    """Resolves (engine, live_model, batch_model) from the engine + model settings.

    - ``live``: stream with the live model; its text is final. ``batch_model``
      is the configured fallback, used only when the stream returns nothing.
    - ``batch``: never connect; transcribe the whole clip with the batch model.
    - ``mix``: stream a live preview with the live model (shown provisional),
      then always transcribe the whole clip with the batch model on stop and
      let that text win (see {@link choose_mix_final}).

    The selected ``model`` is honoured whenever it fits the role the engine
    needs from it: a batch model selected as ``model`` stays the batch model
    in batch/mix (and the live twin previews in mix), a live model stays the
    live model in live/mix (and ``gemini-transcribe-1`` batches in mix).
    An unknown/empty engine derives from the model, as before this setting
    existed: batch model -> ``batch``, anything else -> ``live``.
    """
    clean_model = clean_model_name(model)
    clean_fallback = clean_model_name(fallback_model)

    eng = (engine or "").strip().lower()
    if eng not in TRANSCRIPTION_ENGINES:
        eng = "batch" if is_batch_transcribe_model(clean_model) else "live"

    live_model = clean_model if is_live_model(clean_model) else "gemini-transcribe-live-1"

    if is_batch_transcribe_model(clean_model):
        batch_model = clean_model
    elif eng in ("batch", "mix"):
        batch_model = "gemini-transcribe-1"
    else:  # live: stream-empty fallback keeps the configured fallback model
        batch_model = clean_fallback or "gemini-transcribe-1"

    return eng, live_model, batch_model


def choose_mix_final(batch_text: str = "", live_text: str = "") -> str:
    """The Mix final text: the batch transcript wins when it heard anything.

    An empty batch result means the batch model heard no speech; it never
    overrules a non-empty live preview (that text is kept instead).
    """
    return (batch_text or "").strip() or (live_text or "").strip()


def resolve_plan_from_models(preview_model: str = "", output_model: str = "") -> tuple[str, str, str]:
    """Resolves (engine, live_model, batch_model) from explicit preview/output models.

    - ``live_model``: the cleaned preview model when it is non-empty and a
      live model (see :func:`is_live_model`), else "".
    - ``batch_model``: the cleaned output model when it is non-empty and not
      a live-transcribe model (batch-transcribe and general REST models are
      usable output), else "".
    - ``engine``: both models -> "mix", only live -> "live", only batch ->
      "batch", neither -> "" (all three values empty).
    """
    clean_preview = clean_model_name(preview_model)
    clean_output = clean_model_name(output_model)
    live_model = clean_preview if clean_preview and is_live_model(clean_preview) else ""
    batch_model = (
        clean_output
        if clean_output and not is_live_transcribe_model(clean_output)
        else ""
    )
    if live_model and batch_model:
        engine = "mix"
    elif live_model:
        engine = "live"
    elif batch_model:
        engine = "batch"
    else:
        engine = ""
    return engine, live_model, batch_model


# Ordered (preset_id, label, preview_model, output_model) model presets for
# explicit preview/output selection. An empty slot means that leg is unused.
MODEL_PRESETS = (
    ("35-live", "Gemini 3.5 (Live)", "gemini-3.5-transcribe-live", ""),
    ("35-batch", "Gemini 3.5 (Batch)", "", "gemini-3.5-transcribe"),
    ("35-mix", "Gemini 3.5 (Mix)", "gemini-3.5-transcribe-live", "gemini-3.5-transcribe"),
    ("t1-live", "Gemini Transcribe 1 (Live)", "gemini-transcribe-live-1", ""),
    ("t1-batch", "Gemini Transcribe 1 (Batch)", "", "gemini-transcribe-1"),
    ("t1-mix", "Gemini Transcribe 1 (Mix)", "gemini-transcribe-live-1", "gemini-transcribe-1"),
)


def preset_models(preset_id: str) -> tuple[str, str]:
    """Returns (preview_model, output_model) for a known preset id, else ("", "")."""
    for pid, _label, preview_model, output_model in MODEL_PRESETS:
        if pid == preset_id:
            return preview_model, output_model
    return "", ""


def preset_for_models(preview_model: str = "", output_model: str = "") -> str:
    """Returns the preset id matching the preview/output pair, else "custom".

    Matching uses the exact cleaned pair with the same role-validity rules as
    :func:`resolve_plan_from_models`: a value in the wrong role (e.g. a batch
    model in the preview slot or a live-transcribe model in the output slot)
    counts as "".
    """
    _engine, live_model, batch_model = resolve_plan_from_models(preview_model, output_model)
    for pid, _label, preset_preview, preset_output in MODEL_PRESETS:
        if (preset_preview, preset_output) == (live_model, batch_model):
            return pid
    return "custom"


def build_system_prompt(
    language_mode: str = "bn_primary",
    correction_level: str = "high",
    custom_vocabulary: str = "",
) -> str:
    """Combines language/script rules (incl. anti-Hindi) with correction rules."""
    lang_block = LANGUAGE_INSTRUCTIONS.get(language_mode, LANGUAGE_INSTRUCTIONS["bn_primary"])
    corr_block = CORRECTION_INSTRUCTIONS.get(correction_level, CORRECTION_INSTRUCTIONS["high"])
    vocab_block = _format_vocabulary_block(custom_vocabulary)
    return (
        "You are an ultra-precise, real-time speech-to-text dictation engine for Windows.\n"
        "Your task is to transcribe spoken audio directly into written text for apps like WhatsApp, Discord, Messenger, and Microsoft Office.\n\n"
        f"{lang_block}\n\n{corr_block}{vocab_block}\n\n{STRICT_OUTPUT_SUFFIX}"
    )


# Targets the Translator supports. Single specific languages only: mixed
# modes ("bn_primary", "auto") have no single output language to translate to.
TRANSLATE_TARGETS = ("bn_only", "en_only")

TRANSLATE_TARGET_NAMES = {
    "bn_only": "Bangla (Bengali script)",
    "en_only": "English (Latin script)",
}


def resolve_translate_target(translator_enabled: bool, language_mode: str) -> Optional[str]:
    """Returns the translation target, or None when translation must be skipped.

    Translation only works if the user selected a specific single language
    (Bangla-only or English-only). Mixed modes return None.
    """
    if not translator_enabled:
        return None
    if language_mode in TRANSLATE_TARGETS:
        return language_mode
    return None


def build_translate_prompt(
    target: str = "en_only",
    correction_level: str = "high",
    custom_vocabulary: str = "",
) -> str:
    """Prompt for the post-dictation translation pass (whole phrase in, translated out)."""
    if target not in TRANSLATE_TARGET_NAMES:
        target = "en_only"
    lang_block = LANGUAGE_INSTRUCTIONS.get(target, LANGUAGE_INSTRUCTIONS["bn_only"])
    corr_block = CORRECTION_INSTRUCTIONS.get(correction_level, CORRECTION_INSTRUCTIONS["high"])
    vocab_block = _format_vocabulary_block(custom_vocabulary)
    return (
        "You are a translation engine for Windows speech-to-text dictation.\n"
        "You receive the FULL finalized dictation AFTER it has ended. The speaker "
        "spoke Bangla, English, or a mix of both.\n"
        f"Translate the whole text into {TRANSLATE_TARGET_NAMES[target]}:\n"
        "1. Preserve the speaker's full meaning: no additions, no omissions.\n"
        "2. Fix any language/script mistakes as part of translation.\n\n"
        f"{lang_block}\n\n{corr_block}{vocab_block}\n\n{STRICT_OUTPUT_SUFFIX}"
    )


TONE_MODES = ("off", "professional", "humanizer", "casual", "concise")

TONE_INSTRUCTIONS: dict[str, str] = {
    "professional": (
        "TONE - PROFESSIONAL:\n"
        "Rewrite in a polished, courteous, workplace-ready tone; best for professional "
        "messages and conversations. Use polite, clear, professional phrasing while "
        "keeping the wording natural.\n"
        "Preserve the speaker's true meaning, names, and numbers; add no new content."
    ),
    "humanizer": (
        "TONE - HUMANIZER:\n"
        "Apply a humanizer rewrite with natural human phrasing: remove robotic, "
        "AI-sounding, or formulaic wording so the text sounds like a real person "
        "wrote it. Keep the user's voice and speaking style.\n"
        "Preserve the speaker's true meaning, names, and numbers; add no new content."
    ),
    "casual": (
        "TONE - CASUAL:\n"
        "Rewrite in a casual, relaxed, friendly, everyday tone, as in casual "
        "conversation with someone familiar. Keep it natural and easygoing, "
        "without forced slang.\n"
        "Preserve the speaker's true meaning, names, and numbers; add no new content."
    ),
    "concise": (
        "TONE - CONCISE:\n"
        "Apply a concise rewrite: make the text shorter and clearer by removing "
        "redundancy and filler and tightening the phrasing, while keeping all "
        "key information.\n"
        "Preserve the speaker's true meaning, names, and numbers; add no new content."
    ),
}


def build_post_pass_prompt(
    language_mode: str = "bn_primary",
    correction_level: str = "high",
    custom_vocabulary: str = "",
    rewrite_enabled: bool = False,
    tone: str = "off",
) -> str:
    """Prompt for the combined post-dictation rewrite/tone pass.

    One prompt serves both optional post-passes: the base rewrite-engine
    framing, the rewrite fix list (only when ``rewrite_enabled``), the tone
    block (only when ``tone`` is a known tone mode), then the language,
    correction, and custom-vocabulary blocks plus the strict-output suffix.

    When neither the rewrite pass nor a tone mode is active, returns "" —
    the caller should not make a model call in that case.
    """
    tone_block = TONE_INSTRUCTIONS.get(tone, "") if tone else ""
    if not rewrite_enabled and not tone_block:
        return ""
    lang_block = LANGUAGE_INSTRUCTIONS.get(language_mode, LANGUAGE_INSTRUCTIONS["bn_primary"])
    corr_block = CORRECTION_INSTRUCTIONS.get(correction_level, CORRECTION_INSTRUCTIONS["high"])
    vocab_block = _format_vocabulary_block(custom_vocabulary)
    prompt = (
        "You are a post-dictation rewrite engine for Windows speech-to-text.\n"
        "You receive the FULL finalized phrase AFTER dictation has ended.\n"
    )
    if rewrite_enabled:
        prompt += (
            "Rewrite the whole phrase to fix language and dual-language (script) issues:\n"
            "1. Move any Hindi/Devanagari words into the correct script per the language rules.\n"
            "2. Fix script mixing word-by-word across the entire sentence (e.g. Bangla words in Latin -> Bengali script).\n"
            "3. Keep the speaker's true meaning: do not add new content, do not drop content.\n"
        )
    if tone_block:
        if rewrite_enabled:
            prompt += "\n"
        prompt += tone_block + "\n"
    prompt += f"\n{lang_block}\n\n{corr_block}{vocab_block}\n\n{STRICT_OUTPUT_SUFFIX}"
    return prompt


def build_rewrite_prompt(
    language_mode: str = "bn_primary",
    correction_level: str = "high",
    custom_vocabulary: str = "",
) -> str:
    """Prompt for the post-dictation full-phrase rewrite pass.

    Unlike the live transcription prompt (which guides streaming audio
    transcription), this one takes the WHOLE finalized phrase as text and
    rewrites it: fixing language/script mistakes across the full sentence
    (Hindi/Devanagari leaks, wrong-script words, Banglish script mixing)
    while preserving the speaker's true intent.

    Delegates to :func:`build_post_pass_prompt` with the rewrite pass on and
    no tone, so the combined post-pass prompt stays identical to this one.
    """
    return build_post_pass_prompt(
        language_mode=language_mode,
        correction_level=correction_level,
        custom_vocabulary=custom_vocabulary,
        rewrite_enabled=True,
        tone="off",
    )


# Documented transcription controls for gemini-*-transcribe-live (Live API):
# - inputAudioTranscription.mode: "SMART" (filler cleanup + formatting) or
#   "VERBATIM" (exact words). Mapped from correction_level. NOTE the casing:
#   the Live API and generateContent spell these uppercase, while the
#   Interactions API spells them lowercase ("smart"/"verbatim").
# - inputAudioTranscription.languageCodes: full BCP-47 hints that reduce
#   wrong-language detection (e.g. Hindi leak on Bangla speech), especially
#   on short clips. This is the documented language lock — system-instruction
#   prose alone does not reliably constrain the transcribe model.
# - inputAudioTranscription.customVocabulary: native speech-biasing terms
#   (up to 1,000; best results with ~100), in addition to the prompt block.
TRANSCRIBE_MODES = {"high": "SMART", "normal": "SMART", "verbatim": "VERBATIM"}
TRANSCRIBE_LANGUAGE_HINTS = {
    "bn_primary": ["bn-BD", "en-US"],
    "bn_only": ["bn-BD"],
    "en_only": ["en-US"],
    "auto": ["bn-BD", "en-US"],
}


def transcribe_mode(correction_level: str = "high") -> str:
    """Documented Live/generateContent transcription mode for a correction level."""
    return TRANSCRIBE_MODES.get(correction_level, "SMART")


def transcribe_language_hints(language_mode: str = "bn_primary") -> list:
    """Documented inputAudioTranscription.languageCodes for a language mode."""
    return list(TRANSCRIBE_LANGUAGE_HINTS.get(language_mode, TRANSCRIBE_LANGUAGE_HINTS["bn_primary"]))


def contains_devanagari(text: str) -> bool:
    """True if text contains any Devanagari codepoint (U+0900–U+097F). Used for leak warnings."""
    for ch in text or "":
        if '\u0900' <= ch <= '\u097f':
            return True
    return False


# Back-compat: old code imported SYSTEM_INSTRUCTIONS["high"|"normal"|"verbatim"].
# Keep the same keys working, now built with the default bn_primary language block.
SYSTEM_INSTRUCTIONS = {
    "high": build_system_prompt("bn_primary", "high"),
    "normal": build_system_prompt("bn_primary", "normal"),
    "verbatim": build_system_prompt("bn_primary", "verbatim"),
}


class GeminiLiveSession:
    """
    Manages persistent Live WebSocket session with Google AI Studio.
    Streams 16kHz PCM audio via realtimeInput, sends turnComplete via clientContent,
    and captures real-time transcript deltas (interimInputTranscription, inputTranscription, modelTurn).
    """

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-transcribe-live-1",
        fallback_model: str = "gemini-transcribe-1",
        correction_level: str = "high",
        language_mode: str = "bn_primary",
        custom_vocabulary: str = "",
        on_text_delta: Optional[Callable[[str], None]] = None,
        on_turn_complete: Optional[Callable[[str], None]] = None,
        on_status_change: Optional[Callable[[str], None]] = None,
    ):
        self.api_key = api_key
        self.model = model
        self.fallback_model = fallback_model
        self.correction_level = correction_level
        self.language_mode = language_mode or "bn_primary"
        self.custom_vocabulary = custom_vocabulary or ""
        self.on_text_delta = on_text_delta
        self.on_turn_complete = on_turn_complete
        self.on_status_change = on_status_change

        self.ws = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self._is_running = False
        self._is_connected = False
        self._current_transcript = ""
        self.committed_text = ""
        self.interim_text = ""
        self._send_queue: Optional[asyncio.Queue[Union[bytes, dict, None]]] = None
        # Chunks arriving before the WebSocket is ready were previously DROPPED,
        # truncating the start of every utterance (short clips mis-detect as
        # Hindi). Buffer them and flush in order once the send loop starts.
        self._pending_chunks: list = []
        self._pending_lock = threading.Lock()

    def _get_model_name(self, model: str) -> str:
        if not model.startswith("models/"):
            return f"models/{model}"
        return model

    def _get_system_prompt(self) -> str:
        return build_system_prompt(
            self.language_mode, self.correction_level, self.custom_vocabulary
        )

    def _get_transcribe_mode(self) -> str:
        return transcribe_mode(self.correction_level)

    def _get_language_hints(self) -> list:
        return transcribe_language_hints(self.language_mode)

    def _get_custom_vocabulary(self) -> list:
        """Native speech-biasing terms (documented limit: 1,000 terms)."""
        return parse_custom_vocabulary(self.custom_vocabulary)[:1000]

    def _build_setup_message(self) -> dict:
        """Pure builder for the Bidi setup handshake (testable, no I/O)."""
        transcription: dict = {
            "mode": self._get_transcribe_mode(),
            "languageCodes": self._get_language_hints(),
        }
        terms = self._get_custom_vocabulary()
        if terms:
            transcription["customVocabulary"] = terms
        return {
            "setup": {
                "model": self._get_model_name(self.model),
                "generationConfig": {
                    "responseModalities": ["TEXT"],
                    "temperature": 0.1,
                },
                "systemInstruction": {
                    "parts": [
                        {
                            "text": self._get_system_prompt()
                        }
                    ]
                },
                # Documented language lock + formatting control. Without
                # languageCodes the server guesses per clip (Hindi leak).
                "inputAudioTranscription": transcription,
            }
        }

    def _get_ws_url(self) -> str:
        """Live API WebSocket endpoint (v1beta, as in the current docs)."""
        return (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService."
            f"BidiGenerateContent?key={self.api_key}"
        )

    def set_language_mode(self, language_mode: str):
        """Updates language live (takes effect on next turn; no reconnect needed)."""
        if language_mode in LANGUAGE_INSTRUCTIONS:
            self.language_mode = language_mode

    def set_correction_level(self, correction_level: str):
        if correction_level in CORRECTION_INSTRUCTIONS:
            self.correction_level = correction_level

    def start(self):
        """Starts the asynchronous WebSocket loop in a background thread."""
        if self._is_running:
            return
        self._is_running = True
        self.thread = threading.Thread(target=self._run_event_loop, daemon=True)
        self.thread.start()

    def _run_event_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self._send_queue = asyncio.Queue()
        try:
            self.loop.run_until_complete(self._connect_and_stream())
        except Exception as e:
            print(f"[GeminiLive] Event loop ended: {e}")
        finally:
            self._is_running = False
            self._is_connected = False

    async def _connect_and_stream(self):
        import websockets

        target_model = self.model
        url = self._get_ws_url()

        if self.on_status_change:
            self.on_status_change("connecting")

        try:
            async with websockets.connect(url, max_size=10 * 1024 * 1024) as ws:
                self.ws = ws
                self._is_connected = True
                print(f"[GeminiLive] WebSocket connected for model: {target_model}")
                if self.on_status_change:
                    self.on_status_change("ready")

                # Step 1: Send setup handshake
                await ws.send(json.dumps(self._build_setup_message()))

                # Step 2: Concurrently receive messages and send audio/control messages.
                # Docs: clients must wait for setupComplete before streaming audio;
                # sending earlier can cancel the session / drop short clips.
                setup_done = asyncio.Event()
                receive_task = asyncio.create_task(self._receive_loop(ws, setup_done))
                send_task = asyncio.create_task(self._send_loop(ws, setup_done))

                done, pending = await asyncio.wait(
                    [receive_task, send_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()

        except Exception as e:
            print(f"[GeminiLive] Connection error: {e}")
            if self.on_status_change:
                self.on_status_change("error")
        finally:
            self._is_connected = False
            self.ws = None

    def _apply_server_content(self, server_content: dict):
        """Applies one serverContent payload to the transcript buffers.

        Mode semantics (gemini-transcribe-live-1 / 3.5-transcribe-live docs):
        - VERBATIM: inputTranscription.text is only the finished segment ->
          append it to the committed buffer.
        - SMART: inputTranscription.text is the ENTIRE cumulative session
          transcript (cleaned/formatted, voice edits applied) -> REPLACE
          the buffer. Appending here duplicates earlier turns. An unset
          text means the session text was cleared -> treat as "".
        Interim text is a live preview only (committed + interim); in SMART
        mode it streams the literal spoken words until the final replaces it.
        """
        server_content = server_content or {}

        # 1. Interim Real-Time Transcription (transcribe-live models)
        interim = server_content.get("interimInputTranscription")
        if interim and interim.get("text"):
            txt = interim["text"]
            self.interim_text = txt
            full = (self.committed_text + " " + txt).strip() if self.committed_text else txt
            self._current_transcript = full
            if self.on_text_delta:
                self.on_text_delta(full)

        # 2. Final Input Transcription (transcribe-live models)
        if "inputTranscription" in server_content:
            final_inp = server_content.get("inputTranscription") or {}
            txt = (final_inp.get("text") or "").strip()
            if self._get_transcribe_mode() == "SMART":
                self.committed_text = txt
            elif txt:
                if self.committed_text:
                    self.committed_text = self.committed_text.rstrip() + " " + txt
                else:
                    self.committed_text = txt
            self.interim_text = ""
            self._current_transcript = self.committed_text
            if self.on_text_delta:
                self.on_text_delta(self.committed_text)

        # 3. Model Turn (gemini-2.0-flash / conversational live model)
        model_turn = server_content.get("modelTurn")
        if model_turn:
            parts = model_turn.get("parts", [])
            for part in parts:
                text = part.get("text", "")
                if text:
                    self._current_transcript += text
                    if self.on_text_delta:
                        self.on_text_delta(self._current_transcript)

    async def _receive_loop(self, ws, setup_done=None):
        """Processes real-time server messages and handles all Gemini Live formats."""
        try:
            async for message in ws:
                data = json.loads(message)

                # 1. Setup response
                if "setupComplete" in data:
                    print("[GeminiLive] Setup completed by server.")
                    if setup_done is not None:
                        setup_done.set()
                    continue

                server_content = data.get("serverContent", {})

                self._apply_server_content(server_content)

                # Turn Complete notification
                if server_content.get("turnComplete"):
                    final_text = self._current_transcript.strip()
                    print(f"[GeminiLive] Turn complete received with text: {final_text}")
                    if contains_devanagari(final_text):
                        print("[GeminiLive] WARNING: transcript contains Devanagari "
                              f"(mode={self.language_mode}); prompt forbids Hindi.")
                    if final_text and self.on_turn_complete:
                        self.on_turn_complete(final_text)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[GeminiLive] Receive loop error: {e}")

    async def _send_loop(self, ws, setup_done=None):
        """Pulls audio chunks or control messages from queue and sends to WebSocket."""
        # Wait for setupComplete before streaming (docs: earlier audio can be
        # dropped). Timeout fallback so a missing message never wedges us.
        if setup_done is not None:
            try:
                await asyncio.wait_for(setup_done.wait(), timeout=5.0)
            except (asyncio.TimeoutError, TimeoutError):
                print("[GeminiLive] setupComplete not seen; sending anyway.")
        # Flush anything buffered while connecting, in original order.
        try:
            with self._pending_lock:
                pending = list(self._pending_chunks)
                self._pending_chunks.clear()
            for chunk in pending:
                b64_audio = base64.b64encode(chunk).decode("utf-8")
                media_msg = {
                    "realtimeInput": {
                        "mediaChunks": [
                            {
                                "mimeType": "audio/pcm;rate=16000",
                                "data": b64_audio,
                            }
                        ]
                    }
                }
                await ws.send(json.dumps(media_msg))
            if pending:
                print(f"[GeminiLive] Flushed {len(pending)} buffered audio chunk(s).")
        except Exception as e:
            print(f"[GeminiLive] Flush error: {e}")
        try:
            while self._is_running:
                item = await self._send_queue.get()
                if item is None:
                    break

                if isinstance(item, bytes):
                    # Audio chunk -> realtimeInput
                    b64_audio = base64.b64encode(item).decode("utf-8")
                    media_msg = {
                        "realtimeInput": {
                            "mediaChunks": [
                                {
                                    "mimeType": "audio/pcm;rate=16000",
                                    "data": b64_audio,
                                }
                            ]
                        }
                    }
                    await ws.send(json.dumps(media_msg))

                elif isinstance(item, dict):
                    # Control message (e.g. clientContent: turnComplete)
                    await ws.send(json.dumps(item))

                self._send_queue.task_done()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[GeminiLive] Send loop error: {e}")

    def send_pcm_chunk(self, chunk: bytes):
        """Thread-safe submission of a PCM chunk (buffers if socket not ready yet)."""
        if not chunk or not self._is_running:
            return
        try:
            if self.loop and self._send_queue:
                self.loop.call_soon_threadsafe(self._send_queue.put_nowait, chunk)
                return
        except Exception:
            pass
        # Event loop / queue not ready yet (connecting) -> buffer, don't drop.
        try:
            with self._pending_lock:
                if len(self._pending_chunks) < 200:  # ~20s cap
                    self._pending_chunks.append(chunk)
        except Exception:
            pass

    def finish_turn(self):
        """
        Signals the model that speech is finished so it finalizes transcription.
        Sends clientContent with turnComplete: true.
        """
        finish_msg = {
            "clientContent": {
                "turns": [{"role": "user", "parts": []}],
                "turnComplete": True,
            }
        }
        if self.loop and self._send_queue and self._is_running:
            self.loop.call_soon_threadsafe(self._send_queue.put_nowait, finish_msg)

    def reset_transcript(self):
        self._current_transcript = ""
        self.committed_text = ""
        self.interim_text = ""

    def stop(self):
        """Gracefully closes the WebSocket session."""
        self._is_running = False
        if self.loop and self._send_queue:
            self.loop.call_soon_threadsafe(self._send_queue.put_nowait, None)


# WAV clips up to this size go inline in the generateContent request; longer
# ones use the Files API (resumable upload), like the OpenCode plugin's batch
# client. 15 MB of WAV is ~8 minutes of 16 kHz speech — well under the
# documented 100 MB inline request limit, and keeps ordinary dictations to a
# single request.
INLINE_WAV_LIMIT_BYTES = 15 * 1024 * 1024


class GeminiTranscribeFallback:
    """
    High-reliability REST fallback client (generateContent).

    Model routing:
    - Batch ASR models (gemini-transcribe-1, gemini-3.5-transcribe) get the
      documented audioTranscriptionConfig (languageCodes, customVocabulary,
      SMART/VERBATIM mode) alongside the usual script-rules prompt, and the
      reply is read from parts[].audioTranscription.text.
    - Live-only ASR models (gemini-transcribe-live-1, gemini-3.5-transcribe-
      live) cannot do REST at all, so they reroute to gemini-transcribe-1.
    - Any other model (e.g. gemini-2.0-flash) keeps the plain prompt+audio
      payload it has always used.
    """

    @staticmethod
    def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return wav_buffer.getvalue()

    @staticmethod
    def _pcm_to_wav_base64(pcm_bytes: bytes, sample_rate: int = 16000) -> str:
        return base64.b64encode(
            GeminiTranscribeFallback._pcm_to_wav_bytes(pcm_bytes, sample_rate)
        ).decode("utf-8")

    @staticmethod
    def _build_payload(
        clean_model: str,
        audio_part: dict,
        prompt: str,
        correction_level: str = "high",
        language_mode: str = "bn_primary",
        custom_vocabulary: str = "",
    ) -> dict:
        """Pure generateContent payload builder (testable, no I/O).

        `audio_part` is a ready-made Part: ``inlineData`` for short clips or
        ``fileData`` (Files API URI) for long ones.
        """
        generation_config: dict = {"temperature": 0.1}
        if is_batch_transcribe_model(clean_model):
            transcription: dict = {
                "languageCodes": transcribe_language_hints(language_mode),
                "mode": transcribe_mode(correction_level),
            }
            terms = parse_custom_vocabulary(custom_vocabulary)[:1000]
            if terms:
                transcription["customVocabulary"] = terms
            generation_config["audioTranscriptionConfig"] = transcription
        return {
            "contents": [
                {
                    "parts": [
                        {"text": prompt + "\n\nTranscribe the following spoken audio accurately:"},
                        audio_part,
                    ]
                }
            ],
            "generationConfig": generation_config,
        }

    @staticmethod
    def _parse_response_text(res_json: dict) -> str:
        """Extracts transcript text from a generateContent response.

        Batch ASR replies carry parts[].audioTranscription.text (join all
        parts with spaces, per the docs); general models use parts[].text.
        """
        candidates = (res_json or {}).get("candidates", []) or []
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts", []) or []
        audio_texts = [
            (part.get("audioTranscription") or {}).get("text", "").strip()
            for part in parts
            if (part.get("audioTranscription") or {}).get("text")
        ]
        if audio_texts:
            return " ".join(audio_texts).strip()
        if parts:
            return (parts[0].get("text", "") or "").strip()
        return ""

    @staticmethod
    def _upload_wav_file(wav_bytes: bytes, api_key: str, timeout: int = 30):
        """Uploads a WAV clip via the Files API resumable protocol.

        Returns ``(fileData_part, file_name)`` once the file is ACTIVE, or
        ``(None, file_name_or_None)`` on failure. The caller deletes the file
        (best effort) once transcription is done; leftovers expire after 48h.
        """
        file_name = None
        try:
            # Step 1: start a resumable upload; the upload URL comes back in
            # a response header, not the body.
            start_req = urllib.request.Request(
                "https://generativelanguage.googleapis.com/upload/v1beta/files",
                data=json.dumps({"file": {"display_name": "self-whisper-dictation.wav"}}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                    "X-Goog-Upload-Protocol": "resumable",
                    "X-Goog-Upload-Command": "start",
                    "X-Goog-Upload-Header-Content-Length": str(len(wav_bytes)),
                    "X-Goog-Upload-Header-Content-Type": "audio/wav",
                },
                method="POST",
            )
            with urllib.request.urlopen(start_req, timeout=timeout) as resp:
                upload_url = resp.headers.get("x-goog-upload-url")
                resp.read()
            if not upload_url:
                print("[GeminiFallback] Files API start returned no upload URL.")
                return None, None

            # Step 2: send the bytes to that address in one upload+finalize.
            upload_req = urllib.request.Request(
                upload_url,
                data=wav_bytes,
                headers={
                    "Content-Type": "audio/wav",
                    "X-Goog-Upload-Offset": "0",
                    "X-Goog-Upload-Command": "upload, finalize",
                },
                method="POST",
            )
            with urllib.request.urlopen(upload_req, timeout=max(timeout, 60)) as resp:
                file_info = json.loads(resp.read().decode("utf-8")).get("file", {}) or {}
            file_name = file_info.get("name")
            uri = file_info.get("uri")
            state = file_info.get("state")
            if not file_name or not uri:
                print("[GeminiFallback] Files API upload was not accepted.")
                return None, file_name

            # Step 3: a fresh upload may still be PROCESSING; poll (bounded)
            # until ACTIVE — the model can only read ACTIVE files.
            deadline = time.time() + 180
            while state != "ACTIVE":
                if state == "FAILED":
                    print("[GeminiFallback] Files API processing failed for the upload.")
                    return None, file_name
                if time.time() > deadline:
                    print("[GeminiFallback] Uploaded recording did not become ready in time.")
                    return None, file_name
                time.sleep(1)
                get_req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/{file_name}",
                    headers={"x-goog-api-key": api_key},
                    method="GET",
                )
                with urllib.request.urlopen(get_req, timeout=timeout) as resp:
                    state = json.loads(resp.read().decode("utf-8")).get("state", state)

            return {"fileData": {"fileUri": uri, "mimeType": "audio/wav"}}, file_name
        except urllib.error.HTTPError as e:
            try:
                err_msg = e.read().decode("utf-8")
            except Exception:
                err_msg = str(e)
            print(f"[GeminiFallback] Files API HTTP Error: {e.code} - {err_msg}")
        except Exception as e:
            print(f"[GeminiFallback] Files API upload error: {e}")
        return None, file_name

    @staticmethod
    def _delete_uploaded_file(file_name: str, api_key: str) -> None:
        """Best-effort delete of a Files API upload (leftovers expire in 48h)."""
        if not file_name:
            return
        try:
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/{file_name}",
                headers={"x-goog-api-key": api_key},
                method="DELETE",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                resp.read()
        except Exception:
            pass

    @staticmethod
    def transcribe_audio_clip(
        pcm_bytes: bytes,
        api_key: str,
        model: str = "gemini-transcribe-1",
        sample_rate: int = 16000,
        correction_level: str = "high",
        language_mode: str = "bn_primary",
        custom_vocabulary: str = "",
        timeout: int = 12,
    ) -> str:
        if not pcm_bytes:
            return ""

        clean_model = clean_model_name(model)
        if is_live_transcribe_model(clean_model):
            # Live-only models have no REST endpoint; their batch twin does.
            clean_model = "gemini-transcribe-1"

        wav_bytes = GeminiTranscribeFallback._pcm_to_wav_bytes(pcm_bytes, sample_rate)
        uploaded_name = None
        try:
            if len(wav_bytes) <= INLINE_WAV_LIMIT_BYTES:
                audio_part = {
                    "inlineData": {
                        "mimeType": "audio/wav",
                        "data": base64.b64encode(wav_bytes).decode("utf-8"),
                    }
                }
            else:
                # Long clip: Files API upload instead of a giant inline body.
                audio_part, uploaded_name = GeminiTranscribeFallback._upload_wav_file(
                    wav_bytes, api_key, timeout=timeout
                )
                if audio_part is None:
                    return ""

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{clean_model}:generateContent?key={api_key}"

            prompt = build_system_prompt(language_mode, correction_level, custom_vocabulary)
            payload = GeminiTranscribeFallback._build_payload(
                clean_model, audio_part, prompt,
                correction_level=correction_level,
                language_mode=language_mode,
                custom_vocabulary=custom_vocabulary,
            )

            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            try:
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    res_json = json.loads(response.read().decode("utf-8"))
                    text = GeminiTranscribeFallback._parse_response_text(res_json)
                    if text and contains_devanagari(text):
                        print("[GeminiFallback] WARNING: fallback output contains "
                              f"Devanagari (mode={language_mode}); prompt forbids Hindi.")
                    return text
            except urllib.error.HTTPError as e:
                try:
                    err_msg = e.read().decode("utf-8")
                except Exception:
                    err_msg = str(e)
                print(f"[GeminiFallback] HTTP Error: {e.code} - {err_msg}")
            except Exception as e:
                print(f"[GeminiFallback] Request Error: {e}")

            return ""
        finally:
            if uploaded_name:
                GeminiTranscribeFallback._delete_uploaded_file(uploaded_name, api_key)


class GeminiRewrite:
    """
    Post-dictation full-phrase rewrite client (text-only REST call).

    When enabled in Settings, the finalized transcript is sent back through
    a REST model with the rewrite prompt so language/dual-language issues
    are fixed across the WHOLE phrase (not just streaming deltas).
    Returns "" on any failure so the caller can fall back to the original.
    """

    @staticmethod
    def rewrite_text(
        text: str,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        language_mode: str = "bn_primary",
        correction_level: str = "high",
        timeout: int = 12,
        custom_vocabulary: str = "",
    ) -> str:
        clean = (text or "").strip()
        if not clean or not (api_key or "").strip():
            return clean

        prompt = build_rewrite_prompt(language_mode, correction_level, custom_vocabulary)
        task = (
            "Rewrite the following dictation result. "
            "Return ONLY the rewritten text:\n" + clean
        )
        return GeminiRewrite._post_text(
            prompt, task, clean, api_key, model, timeout,
            tag="Rewrite", language_mode=language_mode,
        )

    @staticmethod
    def post_pass_text(
        text: str,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        language_mode: str = "bn_primary",
        correction_level: str = "high",
        custom_vocabulary: str = "",
        rewrite_enabled: bool = False,
        tone: str = "off",
        timeout: int = 12,
    ) -> str:
        """Runs ONE combined rewrite/tone post-pass on the finalized phrase.

        Returns "" (with no network call) when neither the rewrite pass nor
        a tone mode is active. Otherwise makes a single text-only REST call
        with :func:`build_post_pass_prompt`; returns "" on failure so the
        caller can fall back to the original text.
        """
        if not rewrite_enabled and tone not in TONE_INSTRUCTIONS:
            return ""

        clean = (text or "").strip()
        if not clean or not (api_key or "").strip():
            return clean

        prompt = build_post_pass_prompt(
            language_mode=language_mode,
            correction_level=correction_level,
            custom_vocabulary=custom_vocabulary,
            rewrite_enabled=rewrite_enabled,
            tone=tone,
        )
        if not prompt:
            return ""
        task = (
            "Polish the following dictation result. "
            "Return ONLY the rewritten text:\n" + clean
        )
        return GeminiRewrite._post_text(
            prompt, task, clean, api_key, model, timeout,
            tag="Post-pass", language_mode=language_mode,
        )

    @staticmethod
    def tone_text(
        text: str,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        language_mode: str = "bn_primary",
        correction_level: str = "high",
        custom_vocabulary: str = "",
        tone: str = "off",
        timeout: int = 12,
    ) -> str:
        """Tone-only convenience wrapper around :meth:`post_pass_text`.

        Runs the tone pass with the rewrite pass disabled; returns "" (no
        network call) when ``tone`` is "off" or unknown.
        """
        return GeminiRewrite.post_pass_text(
            text,
            api_key,
            model=model,
            language_mode=language_mode,
            correction_level=correction_level,
            custom_vocabulary=custom_vocabulary,
            rewrite_enabled=False,
            tone=tone,
            timeout=timeout,
        )

    @staticmethod
    def translate_text(
        text: str,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        target: str = "en_only",
        correction_level: str = "high",
        timeout: int = 12,
        custom_vocabulary: str = "",
    ) -> str:
        """Translates the whole finalized phrase into a specific language.

        target must be a single language ("bn_only"/"en_only"); anything else
        falls back to "en_only". Returns "" on failure so callers can use the
        original text.
        """
        clean = (text or "").strip()
        if not clean or not (api_key or "").strip():
            return clean
        if target not in TRANSLATE_TARGETS:
            target = "en_only"

        prompt = build_translate_prompt(target, correction_level, custom_vocabulary)
        task = (
            "Translate the following dictation result. "
            "Return ONLY the translated text:\n" + clean
        )
        return GeminiRewrite._post_text(
            prompt, task, clean, api_key, model, timeout,
            tag="Translate", language_mode=target,
        )

    @staticmethod
    def _post_text(
        prompt: str,
        task: str,
        clean: str,
        api_key: str,
        model: str,
        timeout: int,
        tag: str,
        language_mode: str,
    ) -> str:
        """Shared text-only REST call. Returns output text or "" on failure."""
        clean_model = clean_model_name(model) or "gemini-3.5-flash-lite"
        if "transcribe" in clean_model:
            # ASR models (live or batch) transcribe audio; they cannot run
            # this text-only rewrite/translate pass.
            clean_model = "gemini-3.5-flash-lite"

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{clean_model}:generateContent?key={api_key}"

        payload = {
            "contents": [
                {
                    "parts": [{"text": prompt + "\n\n" + task}],
                }
            ],
            "generationConfig": {
                "temperature": 0.1,
            },
        }

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                res_json = json.loads(response.read().decode("utf-8"))
                candidates = res_json.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        out = (parts[0].get("text", "") or "").strip()
                        if contains_devanagari(out):
                            print(f"[GeminiRewrite] WARNING: {tag.lower()} output contains "
                                  f"Devanagari (mode={language_mode}); prompt forbids Hindi.")
                        return out
        except urllib.error.HTTPError as e:
            try:
                err_msg = e.read().decode("utf-8")
            except Exception:
                err_msg = str(e)
            print(f"[GeminiRewrite] HTTP Error: {e.code} - {err_msg}")
        except Exception as e:
            print(f"[GeminiRewrite] Request Error: {e}")

        return ""
