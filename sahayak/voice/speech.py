"""Which speech-to-text settings to use for a screening's language mode.

The language mode is passed all the way to speech-to-text, so bilingual interviews can use
a different model (for example your own fine-tuned Hinglish Whisper) by changing .env only.
"""

from dataclasses import dataclass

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
