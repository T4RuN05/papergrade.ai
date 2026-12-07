"""In-memory multilingual voice transcription for Mark.

Security / infra invariants:
- Audio never touches disk, object storage, or PostgreSQL; bytes live only in memory.
- No local audio decoding: bytes are streamed straight to Gemini as an inline part.
- No transcript text is ever written to application logs.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from google import genai
from google.genai import types

from backend.app.chat.key_pool import get_ordered_chat_keys, mark_key_unhealthy

MAX_AUDIO_BYTES = 512_000
MIN_AUDIO_BYTES = 500
MAX_DURATION_SECONDS = 26.0
DEFAULT_TRANSCRIBE_MODEL = "gemini-3.5-flash-lite"
TRANSCRIBE_TIMEOUT_MS = 15_000

ALLOWED_LANGUAGES = ("en-IN", "hi-IN", "mr-IN", "auto")

# Codec parameters are stripped before matching, so "audio/webm;codecs=opus" is accepted.
ALLOWED_MIME_TYPES = {
    "audio/webm",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/ogg",
    "audio/wav",
    "audio/mpeg",
}
MIME_ALIASES = {
    "audio/m4a": "audio/mp4",
    "audio/x-m4a": "audio/mp4",
}


class UnsupportedAudioType(ValueError):
    """Raised when the uploaded content-type is not an allowed audio format."""


class TranscriptionUnavailable(RuntimeError):
    """Raised when voice transcription cannot run (no keys / provider failure)."""


def normalize_mime_type(content_type: Optional[str]) -> str:
    """Return the normalized MIME type Gemini should receive, or raise."""
    base = (content_type or "").split(";")[0].strip().lower()
    if base not in ALLOWED_MIME_TYPES:
        raise UnsupportedAudioType(f"Unsupported audio type: {base or 'unknown'}")
    return MIME_ALIASES.get(base, base)


def _system_instruction(lang: str) -> str:
    language_rules = {
        "en-IN": (
            "The speaker is using Indian English. Transcribe clean Indian English exactly as spoken."
        ),
        "hi-IN": (
            "The speaker is using Hindi, often mixed with English academic terms. Write Hindi "
            "words in clean Devanagari script (not Roman/phonetic spelling). Keep English academic "
            "terms in Latin script exactly as said, e.g. Physics, Chemistry, Unit Test, Q3, "
            "revaluation, marks, batch."
        ),
        "mr-IN": (
            "The speaker is using Marathi, often mixed with English academic terms. Write Marathi "
            "words in clean Devanagari script (not Roman/phonetic spelling). Keep English academic "
            "terms in Latin script exactly as said, e.g. Physics, Chemistry, Unit Test, Q3, "
            "revaluation, marks, batch."
        ),
        "auto": (
            "Detect the spoken language automatically. It may be English, Hindi, Marathi, or a "
            "mix (Hinglish/Minglish). Write Hindi and Marathi words in clean Devanagari script, "
            "and keep English academic terms in Latin script exactly as said."
        ),
    }
    return (
        "You are a speech-to-text engine for a school exam app. Your ONLY job is to transcribe the "
        "audio verbatim. Never answer the question, never explain, never add commentary, quotes, "
        "labels, or Markdown. Return plain text only.\n"
        f"{language_rules.get(lang, language_rules['auto'])}\n"
        "If the clip contains only silence, noise, or unintelligible sound, return an empty string."
    )


def transcribe_model_name() -> str:
    return (os.getenv("TRANSCRIBE_MODEL") or DEFAULT_TRANSCRIBE_MODEL).strip()


def _supports_thinking(model_name: str) -> bool:
    return model_name.strip().lower().startswith(("gemini-3", "gemini-4"))


def build_generation_config(model_name: str, lang: str) -> types.GenerateContentConfig:
    """Deterministic transcription config; thinking is LOW only for Gemini 3/4."""
    kwargs: Dict[str, Any] = {
        "system_instruction": _system_instruction(lang),
        "temperature": 0.0,
        "max_output_tokens": 256,
    }
    if _supports_thinking(model_name):
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
    return types.GenerateContentConfig(**kwargs)


def _clean_transcript(raw: Optional[str]) -> str:
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text


def transcribe_audio(
    audio_bytes: bytes,
    mime_type: str,
    lang: str = "auto",
    model_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Transcribe raw audio bytes in memory. Returns text, lang, model and token usage."""
    keys = get_ordered_chat_keys()
    if not keys:
        raise TranscriptionUnavailable("Voice transcription is not configured on this server.")

    model = (model_name or transcribe_model_name()).strip()
    config = build_generation_config(model, lang)
    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
    contents = [
        audio_part,
        types.Part.from_text(text="Transcribe this audio verbatim."),
    ]

    last_exc: Optional[Exception] = None
    for api_key in keys:
        try:
            try:
                client = genai.Client(
                    api_key=api_key,
                    http_options=types.HttpOptions(timeout=TRANSCRIBE_TIMEOUT_MS),
                )
            except TypeError:  # older google-genai without http_options
                client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            usage = getattr(resp, "usage_metadata", None)
            return {
                "text": _clean_transcript(getattr(resp, "text", "")),
                "lang": lang,
                "model": model,
                "input_tokens": int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0,
                "output_tokens": int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0,
            }
        except Exception as exc:  # provider/network/4xx — try the next pooled key
            last_exc = exc
            mark_key_unhealthy(api_key)

    # Never echo provider payloads (they can contain pieces of audio) into logs.
    raise TranscriptionUnavailable("Voice transcription is temporarily unavailable.") from last_exc
