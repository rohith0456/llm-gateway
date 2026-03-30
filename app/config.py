"""Central configuration using Pydantic Settings v2."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- App ---
    app_name: str = "LLM Gateway"
    app_version: str = "1.0.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    log_level: str = "INFO"

    # --- API Security ---
    api_key_header: str = "X-API-Key"
    api_keys: list[str] = Field(default_factory=list)
    allowed_tenants: list[str] = Field(default_factory=list)

    # --- Provider API Keys ---
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # --- Default model names ---
    anthropic_default_model: str = "claude-3-5-haiku-20241022"
    anthropic_premium_model: str = "claude-opus-4-5"
    openai_default_model: str = "gpt-4o-mini"
    openai_premium_model: str = "gpt-4o"
    gemini_default_model: str = "gemini-1.5-flash"
    gemini_premium_model: str = "gemini-1.5-pro"
    ollama_default_model: str = "llama3"

    # --- Redis ---
    redis_url: str = "redis://localhost:6379/0"
    cache_ttl_seconds: int = 300
    rate_limit_requests_per_minute: int = 60

    # --- PostgreSQL ---
    database_url: str = "postgresql+asyncpg://gateway:gateway@localhost:5432/llm_gateway"

    # --- Context Optimization ---
    default_token_budget: int = 4096
    max_token_budget: int = 100_000
    answerability_threshold: float = 0.65
    max_expansion_rounds: int = 3

    # --- Routing ---
    default_provider: Literal["anthropic", "openai", "gemini", "ollama"] = "anthropic"
    fallback_provider: Literal["anthropic", "openai", "gemini", "ollama"] = "openai"
    sensitive_data_provider: Literal["ollama"] = "ollama"

    # --- Cost per 1K tokens (USD) ---
    cost_anthropic_haiku_input: float = 0.00025
    cost_anthropic_haiku_output: float = 0.00125
    cost_anthropic_opus_input: float = 0.015
    cost_anthropic_opus_output: float = 0.075
    cost_openai_mini_input: float = 0.00015
    cost_openai_mini_output: float = 0.0006
    cost_openai_4o_input: float = 0.0025
    cost_openai_4o_output: float = 0.01

    # --- Server ---
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_prefix: str = "/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # --- Auth ---
    auth_enabled: bool = False
    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"

    # --- Rate limiting ---
    rate_limit_enabled: bool = True
    redis_prefix_cache: str = "gateway:cache:"
    redis_prefix_ratelimit: str = "gateway:rl:"

    # --- Observability ---
    otlp_endpoint: str = ""
    otlp_enabled: bool = False
    trace_sample_rate: float = 1.0
    prometheus_enabled: bool = True
    metrics_port: int = 9090

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @field_validator("api_keys", "allowed_tenants", "cors_origins", mode="before")
    @classmethod
    def parse_comma_list(cls, v: str | list) -> list[str]:
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
