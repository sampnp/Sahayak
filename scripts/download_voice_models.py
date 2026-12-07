"""Download the local voice models now, so the first voice interview starts quickly.

Run: .venv\\Scripts\\python -m scripts.download_voice_models

- Kokoro text-to-speech (about 340 MB) into data/models/kokoro. Creating the Pipecat
  Kokoro service downloads the files if they are missing (the same as on first use).
- Silero voice activity detection is bundled with Pipecat, so nothing to download.
Optional: the voice interview also downloads these automatically the first time.
"""

from sahayak.config import get_settings


def main() -> None:
    from pipecat.services.kokoro.tts import KokoroTTSService

    settings = get_settings()
    model_dir = settings.data_dir / "models" / "kokoro"
    print(f"Downloading Kokoro voice model to {model_dir} (only if missing, about 340 MB)...")
    KokoroTTSService(
        model_path=str(model_dir / "kokoro-v1.0.onnx"),
        voices_path=str(model_dir / "voices-v1.0.bin"),
        settings=KokoroTTSService.Settings(voice=settings.tts_voice),
    )
    print("Kokoro is ready.")


if __name__ == "__main__":
    main()
