"""Application settings loaded from environment."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_PANEL_MODELS: tuple[str, ...] = (
    "llama3.2:3b",
    "qwen2.5:3b",
    "ministral-3:3b",
    "qwen3:4b",
)

PRIMARY_MODELS: tuple[str, ...] = (
    "llama3.2:3b",
    "qwen2.5:3b",
)


class Settings(BaseSettings):
    """Global CanaryLab configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    db_path: str = Field(default="canarylab.db", alias="CANARYLAB_DB_PATH")
    ollama_host: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_HOST")
    num_ctx: int = Field(default=8192, alias="CANARYLAB_NUM_CTX")
    temperature: float = Field(default=0.0, alias="CANARYLAB_TEMPERATURE")
    seed: int = Field(default=1234, alias="CANARYLAB_SEED")
    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_judge_model: str = Field(default="openai/gpt-oss-20b", alias="GROQ_JUDGE_MODEL")
    ollama_judge_model: str = Field(default="qwen2.5:3b", alias="OLLAMA_JUDGE_MODEL")
    # Deployed demo: serve stored runs only. Write routes return 403 and the SQLite
    # file is opened read-only (an empty in-memory DB is used if the file is absent).
    read_only: bool = Field(default=False, alias="CANARYLAB_READ_ONLY")
    # Model scoring service (Extension 1): mounts /scans; the research database is read-only.
    scan_service: bool = Field(default=False, alias="CANARYLAB_SCAN_SERVICE")
    # Salt for the visitor IP hashes behind the scan quotas (empty = random per process).
    scan_ip_salt: str = Field(default="", alias="SCAN_IP_SALT")
    # Request header that carries the visitor's IP. Set it only if the host overwrites that
    # header, because otherwise visitors can fake it. Empty = the connecting address.
    scan_client_ip_header: str = Field(default="", alias="SCAN_CLIENT_IP_HEADER")
    # Phase 12 hand-label sample file (empty = results/hand_label_sample.json in the repo).
    hand_sample_path: str = Field(default="", alias="CANARYLAB_HAND_SAMPLE_PATH")
    # Where the API looks for episode transcripts (*.jsonl, or *.jsonl.gz as shipped with the seed).
    transcripts_dir: str = Field(default="transcripts", alias="CANARYLAB_TRANSCRIPTS_DIR")

    @property
    def research_read_only(self) -> bool:
        """True when the research database (db_path) must not be written."""
        return self.read_only or self.scan_service


def get_settings() -> Settings:
    """Return a freshly loaded Settings instance."""
    return Settings()
