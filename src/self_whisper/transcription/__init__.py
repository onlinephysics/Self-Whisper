"""Transcription: Gemini Live client + REST fallback."""

from self_whisper.transcription.gemini_live import (
    GeminiLiveSession,
    GeminiRewrite,
    GeminiTranscribeFallback,
    build_rewrite_prompt,
    build_system_prompt,
    build_translate_prompt,
    choose_mix_final,
    is_batch_transcribe_model,
    is_live_model,
    is_live_transcribe_model,
    parse_custom_vocabulary,
    resolve_transcription_plan,
    resolve_translate_target,
)

__all__ = [
    "GeminiLiveSession",
    "GeminiRewrite",
    "GeminiTranscribeFallback",
    "build_rewrite_prompt",
    "build_system_prompt",
    "build_translate_prompt",
    "choose_mix_final",
    "is_batch_transcribe_model",
    "is_live_model",
    "is_live_transcribe_model",
    "parse_custom_vocabulary",
    "resolve_transcription_plan",
    "resolve_translate_target",
]
