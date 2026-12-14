"""Speech-to-text once per candidate turn: the whole answer in one Whisper request (D74).

Why not Pipecat's GroqSTTService? It sends one request for every stretch of speech between
short pauses (the VAD's 0.2 s). A thinking candidate pauses a lot: one real call made 37
requests for 3 minutes of talking. Groq's free tier allowed this key 100 Whisper requests a day,
so the requests were held back (about 7 s each), queued up, arrived more than a minute late and
were attached to the wrong answers.

Here the candidate's audio is kept from the start of their turn until Pipecat decides the turn
is over (Smart Turn, from the sound alone), and then sent once. The text always belongs to the
right turn, there is one request per answer, and Whisper hears whole sentences, which it
transcribes better than fragments.

The audio is sent as Ogg/Opus, not WAV: a 37 s answer is 147 KB instead of 1.2 MB, and on a home
connection the upload, not Whisper, was the slow part (5.1 s as WAV, 1.55 s as Opus, same words).
"""

import asyncio
import io
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import av
import numpy as np
from loguru import logger
from pipecat.frames.frames import (
    DataFrame,
    Frame,
    InputAudioRawFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# transcribe(ogg_opus_bytes) -> the words in it
TranscribeFunction = Callable[[bytes], Awaitable[str]]

# The VAD needs a moment of speech before it says "speaking", so keep the audio from just before
# the turn starts: otherwise the first word would be cut off.
PRE_ROLL_SECONDS = 0.5

# Opus at 32 kbit/s keeps speech clear for Whisper at about a tenth of the size of WAV.
OPUS_BIT_RATE = 32_000


@dataclass
class CandidateTurnFrame(DataFrame):
    """One whole candidate turn, transcribed. Empty text: only noise. failed: speech-to-text failed."""

    text: str
    failed: bool = False
    # The candidate speaking again causes an interruption, which drops queued frames. Words that
    # were already transcribed must never be dropped that way.
    interruptible: bool = field(default=False, init=False)


def pcm_to_ogg_opus(pcm: bytes, sample_rate: int, num_channels: int) -> bytes:
    """Compress raw 16-bit audio to Ogg/Opus, one of the formats the transcription API accepts.

    PyAV (FFmpeg for Python) is already installed for the WebRTC transport.
    """
    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=sample_rate)
        stream.bit_rate = OPUS_BIT_RATE
        samples = np.frombuffer(pcm, dtype=np.int16).reshape(1, -1)  # "packed": channels interleaved
        frame = av.AudioFrame.from_ndarray(samples, format="s16", layout="mono" if num_channels == 1 else "stereo")
        frame.sample_rate = sample_rate
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):  # flush the encoder
            container.mux(packet)
    return buffer.getvalue()


class TurnTranscriber(FrameProcessor):
    def __init__(self, transcribe: TranscribeFunction, **kwargs) -> None:
        super().__init__(**kwargs)
        self._transcribe = transcribe
        self._pre_roll = b""  # the last PRE_ROLL_SECONDS of audio, always kept
        self._turn_audio: bytearray | None = None  # the current turn's audio (None between turns)
        self._sample_rate = 16000
        self._num_channels = 1
        self._lock = asyncio.Lock()  # one request at a time, so turns stay in order

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, InputAudioRawFrame):
            self._add_audio(frame)
        elif isinstance(frame, UserStartedSpeakingFrame):
            self._turn_audio = bytearray(self._pre_roll)
        elif isinstance(frame, UserStoppedSpeakingFrame) and self._turn_audio is not None:
            pcm, self._turn_audio = bytes(self._turn_audio), None
            # In the background, so audio (and the candidate interrupting) keeps flowing meanwhile.
            self.create_task(self._transcribe_turn(pcm, self._sample_rate, self._num_channels), name="transcribe_turn")

        await self.push_frame(frame, direction)

    def _add_audio(self, frame: InputAudioRawFrame) -> None:
        self._sample_rate, self._num_channels = frame.sample_rate, frame.num_channels
        if self._turn_audio is not None:
            self._turn_audio.extend(frame.audio)
        keep = int(PRE_ROLL_SECONDS * self._sample_rate) * 2 * self._num_channels  # 2 bytes a sample
        self._pre_roll = (self._pre_roll + frame.audio)[-keep:]

    async def _transcribe_turn(self, pcm: bytes, sample_rate: int, num_channels: int) -> None:
        async with self._lock:
            try:
                # Compressing takes about 0.3 s for a long answer: off the event loop, in a thread.
                audio = await asyncio.to_thread(pcm_to_ogg_opus, pcm, sample_rate, num_channels)
                text = (await self._transcribe(audio)).strip()
                logger.debug(f"Transcription: [{text}]")
                result = CandidateTurnFrame(text)
            except Exception:
                logger.exception("Speech-to-text failed for a candidate turn")
                result = CandidateTurnFrame("", failed=True)
            await self.push_frame(result)
