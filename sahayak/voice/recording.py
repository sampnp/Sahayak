"""Save the interview audio as a WAV file the recruiter can play."""

import wave
from pathlib import Path


def save_wav(path: Path, audio: bytes, sample_rate: int, num_channels: int) -> None:
    """Write 16-bit PCM audio (what Pipecat produces) to a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(num_channels)
        wav_file.setsampwidth(2)  # 16-bit samples
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(audio)
