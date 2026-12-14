"""App settings, read from environment variables and the .env file.

Every setting has a safe default for local development, except API keys.
So the app runs with only your keys in .env.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The project root (the folder that holds .env), so paths work from any working directory.
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # unknown lines in .env are not an error
    )

    # --- General ---
    app_env: str = "dev"
    data_dir: Path = PROJECT_ROOT / "data"

    # --- Database ---
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'sahayak.db').as_posix()}"

    # --- Recruiter auth (JWT) ---
    # The default is only for local development. Set your own long random value for anything real.
    jwt_secret: SecretStr = SecretStr("dev-only-secret-change-me-0123456789abcdef")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 8

    # --- URLs ---
    api_base_url: str = "http://localhost:8000"  # where Streamlit finds the API
    public_app_url: str = "http://localhost:8501"  # base for candidate links
    candidate_link_expiry_days: int = 7

    # --- LLM (any OpenAI-compatible endpoint) ---
    llm_api_key: SecretStr | None = None
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_max_retries: int = 5  # the openai SDK retries 429s, 5xx and timeouts with backoff
    llm_timeout_seconds: float = 60.0
    # Live interview calls (a candidate is waiting, maybe in silence on a voice call): fail sooner.
    # Worst case about 3 x 15 s + backoff, instead of about 6 minutes with the patient settings (D62).
    llm_interactive_timeout_seconds: float = 15.0
    llm_interactive_max_retries: int = 2
    llm_max_tokens: int = 1024  # per call, including the model's hidden reasoning
    llm_reasoning_effort: str = "low"  # low | medium | high; empty for models without reasoning

    # --- Speech-to-text (Groq hosted Whisper) ---
    stt_api_key: SecretStr | None = None
    stt_base_url: str = "https://api.groq.com/openai/v1"
    stt_model: str = "whisper-large-v3-turbo"
    stt_language: str = "en"  # English mode: tell Whisper the language (faster, more accurate)
    # One request per candidate answer (D74). A candidate is waiting, so fail fast like live LLM calls.
    stt_timeout_seconds: float = 15.0
    stt_max_retries: int = 2
    # Bilingual mode (Hindi/English/Hinglish). Point these at your own fine-tuned model later;
    # no code changes needed. An empty language lets the model detect it.
    stt_model_bilingual: str = "whisper-large-v3-turbo"
    stt_base_url_bilingual: str = "https://api.groq.com/openai/v1"
    stt_language_bilingual: str = ""

    # --- Voice ---
    public_api_url: str = "http://localhost:8000"  # the API address as the browser sees it
    # How the agent decides the candidate has finished speaking (D73):
    # "smart": a small local model (Smart Turn) listens to how the sentence ends. A finished
    #   sentence gets a quick reply; a mid-sentence pause ("so I... like...") gets up to
    #   VOICE_MAX_PAUSE_SECONDS before the agent speaks.
    # "timer": a fixed VOICE_END_OF_TURN_SECONDS of silence (the first version, D32).
    voice_turn_detection: Literal["smart", "timer"] = "smart"
    voice_max_pause_seconds: float = 3.0
    voice_end_of_turn_seconds: float = 1.0
    vad_stop_seconds: float = 0.2  # how long the VAD waits before calling a pause "stopped speaking"
    tts_voice: str = "af_heart"  # a Kokoro voice

    # --- Retrieval ---
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    retrieval_top_k: int = 3
    retrieval_chunk_chars: int = 400  # rough size of one job description / FAQ chunk
    # A role question whose best JD/FAQ match is below this gets "a recruiter will follow up" with
    # no LLM call (D66). Measured for bge-small on the demo questions (evals.rag_eval retrieval):
    # a different embedding model needs a new measurement.
    retrieval_min_similarity: float = 0.55

    # --- Scoring (LLM-as-judge) ---
    scoring_max_tokens: int = 4000  # the judge writes scores, quotes and reasons for every question

    # --- Interview ---
    # Safety stop: end the interview after this many candidate messages per question.
    max_candidate_turns_per_question: int = 4

    # --- Evaluations (evals/) ---
    # The model that plays the candidate. A different model from the interviewer, so it has its
    # own free-tier quota and doesn't simply agree with the interviewer's way of thinking.
    eval_candidate_model: str = "openai/gpt-oss-20b"

    # --- Langfuse tracing (optional) ---
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: str = "https://cloud.langfuse.com"

    # --- Demo data (seed script) ---
    demo_recruiter_email: str = "demo@sahayak.local"
    demo_recruiter_password: SecretStr = SecretStr("demo12345")

    @property
    def langfuse_enabled(self) -> bool:
        return bool(self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them."""
    return Settings()
