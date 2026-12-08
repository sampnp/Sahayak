"""Save the interview audio as a WAV file the recruiter can play."""

import wave
from pathlib import Path


def append_wav(path: Path, audio: bytes, sample_rate: int, num_channels: int) -> None:
    """Add 16-bit PCM audio (what Pipecat produces) to a WAV file, creating it if needed.

    Appending (not overwriting) keeps the whole interview when a candidate reconnects
    and continues in a second voice call.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    earlier_audio = b""
    if path.exists():
        with wave.open(str(path), "rb") as existing:
            same_format = existing.getframerate() == sample_rate and existing.getnchannels() == num_channels
            if same_format:
                earlier_audio = existing.readframes(existing.getnframes())
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(num_channels)
        wav_file.setsampwidth(2)  # 16-bit samples
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(earlier_audio + audio)
