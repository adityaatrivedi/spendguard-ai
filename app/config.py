"""Application settings and FinOps constants for SpendGuard AI."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SpendGuard AI"
    app_version: str = "1.0.0"
    db_path: str = Field(
        default=str(BASE_DIR / "data" / "spendguard.db"),
        alias="SPENDGUARD_DB_PATH",
    )
    llm_mode: Literal["auto", "local", "gemini", "openai"] = Field(
        default="auto",
        alias="SPENDGUARD_LLM_MODE",
    )
    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    tier1_model: str = Field(default="gemini-3.5-flash-lite", alias="SPENDGUARD_TIER1_MODEL")
    tier2_model: str = Field(default="gemini-3.8-flash", alias="SPENDGUARD_TIER2_MODEL")
    log_level: str = Field(default="INFO", alias="SPENDGUARD_LOG_LEVEL")

    # Tiered escalation thresholds
    tier2_confidence_threshold: float = 0.85
    tier2_amount_threshold_inr: float = 5000.0
    low_confidence_review_threshold: float = 0.75
    duplicate_window_days: int = 7

    # FinOps pricing in INR per 1M tokens (using USD/INR = 85.0)
    usd_to_inr: float = 85.0
    tier1_input_cost_per_1m_inr: float = 8.50     # ~$0.10 / 1M input tokens
    tier1_output_cost_per_1m_inr: float = 34.00   # ~$0.40 / 1M output tokens
    tier2_input_cost_per_1m_inr: float = 110.00   # ~$1.29 / 1M input tokens
    tier2_output_cost_per_1m_inr: float = 360.00  # ~$4.24 / 1M output tokens
    all_tier2_baseline_tokens_in: int = 620
    all_tier2_baseline_tokens_out: int = 200


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
