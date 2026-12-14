"""Which speech-to-text settings to use for a screening's language mode.

The language mode is passed all the way to speech-to-text, so bilingual interviews can use
a different model (for example your own fine-tuned Hinglish Whisper) by changing .env only.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from openai import AsyncOpenAI

from sahayak.config import Settings


@dataclass(frozen=True)
class SttConfig:
    model: str
    base_url: str
    language: str | None  # None = let the model detect the language


def stt_config_for(language_mode: str, settings: Settings) -> SttConfig:
    if language_mode == "bilingual":
        return SttConfig(
            model=settings.stt_model_bilingual,
            base_url=settings.stt_base_url_bilingual,
            language=settings.stt_language_bilingual or None,
        )
    return SttConfig(model=settings.stt_model, base_url=settings.stt_base_url, language=settings.stt_language or None)


def whisper_transcriber(config: SttConfig, settings: Settings) -> Callable[[bytes], Awaitable[str]]:
    """A function that sends one Ogg/Opus file to the Whisper API and returns its text (D74).

    The openai SDK works with any OpenAI-compatible endpoint (Groq here) and retries 429s and
    timeouts with backoff.
    """
    client = AsyncOpenAI(
        api_key=settings.stt_api_key.get_secret_value() if settings.stt_api_key else "",
        base_url=config.base_url,
        timeout=settings.stt_timeout_seconds,
        max_retries=settings.stt_max_retries,
    )

    async def transcribe(audio: bytes) -> str:
        language = {"language": config.language} if config.language else {}  # None: auto-detect
        result = await client.audio.transcriptions.create(model=config.model, file=("answer.ogg", audio), **language)
        return result.text

    return transcribe
