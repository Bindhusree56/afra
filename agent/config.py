"""Application configuration loaded cleanly from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed runtime settings with safe defaults and zero hardcoded secrets."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development", alias="APP_ENV")
    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173", alias="CORS_ORIGINS"
    )

    # LLM settings
    llm_provider: Literal["auto", "gemini", "openai", "anthropic", "deterministic"] = Field(
        default="auto", alias="LLM_PROVIDER"
    )
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3-flash-preview", alias="GEMINI_MODEL")
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    anthropic_model: str = Field(default="claude-3-5-sonnet-20241022", alias="ANTHROPIC_MODEL")

    # Data sources
    sec_user_agent: str = Field(
        default="AFRA-FinancialResearchAgent/1.0 (afra-research@localhost.dev)",
        alias="SEC_USER_AGENT",
    )
    finnhub_api_key: str = Field(default="", alias="FINNHUB_API_KEY")
    news_api_key: str = Field(default="", alias="NEWS_API_KEY")
    tavily_api_key: str = Field(default="", alias="TAVILY_API_KEY")

    # Storage paths
    data_dir: str = Field(default="./data", alias="DATA_DIR")
    sqlite_db_path: str = Field(default="./data/afra_episodic.db", alias="SQLITE_DB_PATH")
    chroma_persist_dir: str = Field(default="./data/chroma", alias="CHROMA_PERSIST_DIR")
    reports_dir: str = Field(default="./data/exports", alias="REPORTS_DIR")

    # Guardrails
    agent_max_iterations: int = Field(default=18, alias="AGENT_MAX_ITERATIONS")
    agent_tool_timeout_seconds: float = Field(default=25.0, alias="AGENT_TOOL_TIMEOUT_SECONDS")
    agent_tool_max_retries: int = Field(default=2, alias="AGENT_TOOL_MAX_RETRIES")
    agent_conflict_threshold_pct: float = Field(default=2.0, alias="AGENT_CONFLICT_THRESHOLD_PCT")
    short_term_token_budget: int = Field(default=12000, alias="SHORT_TERM_TOKEN_BUDGET")

    def resolve_path(self, raw: str) -> Path:
        p = Path(raw)
        return p if p.is_absolute() else (ROOT_DIR / p).resolve()

    @property
    def data_path(self) -> Path:
        path = self.resolve_path(self.data_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def sqlite_path(self) -> Path:
        path = self.resolve_path(self.sqlite_db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def chroma_path(self) -> Path:
        path = self.resolve_path(self.chroma_persist_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def exports_path(self) -> Path:
        path = self.resolve_path(self.reports_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def active_llm_provider(self) -> Literal["gemini", "openai", "anthropic", "deterministic"]:
        if self.llm_provider == "deterministic":
            return "deterministic"
        if self.llm_provider == "gemini" and self.gemini_api_key:
            return "gemini"
        if self.llm_provider == "openai" and self.openai_api_key:
            return "openai"
        if self.llm_provider == "anthropic" and self.anthropic_api_key:
            return "anthropic"
        if self.llm_provider == "auto":
            if self.gemini_api_key:
                return "gemini"
            if self.openai_api_key:
                return "openai"
            if self.anthropic_api_key:
                return "anthropic"
        return "deterministic"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
    return Settings()
