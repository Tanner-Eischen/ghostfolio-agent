"""Configuration management using Pydantic Settings."""

from functools import lru_cache
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve .env relative to project root (directory containing src/), not CWD.
# config.py lives at src/utils/config.py -> parent.parent = src, parent.parent.parent = project root.
# This ensures the key is loaded whether the process is started from repo root,
# frontend/, or any other directory (e.g. IDE, uvicorn from different cwd).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_ENV_FILE = _PROJECT_ROOT / ".env"


def _read_env_key(key: str) -> str:
    """Read a single key from .env at project root (no extra deps). Used as fallback if pydantic didn't load it."""
    if not _ENV_FILE.exists():
        return ""
    try:
        for line in _ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.strip().strip('"').strip("'").strip()
    except OSError:
        pass
    return ""


class Workspace(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    access_token: str = Field(min_length=32, repr=False, pattern=r"^\S+$")
    ghostfolio_token: str = Field(min_length=1, repr=False, pattern=r"^\S+$")
    base_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _inject_openai_key_from_env_file(cls, data: Any) -> Any:
        """Prefer OPENAI_API_KEY from .env when present, so .env wins over stale/empty process env."""
        if not isinstance(data, dict):
            return data
        from_env_file = _read_env_key("OPENAI_API_KEY") if _ENV_FILE.exists() else ""
        # Prefer .env when it has a value so it wins over empty or stale process OPENAI_API_KEY
        if from_env_file:
            data = {**data, "openai_api_key": from_env_file}
        # Prefer .env for use_mock_data so local .env wins over process env (e.g. USE_MOCK_DATA=true in shell)
        use_mock_raw = _read_env_key("USE_MOCK_DATA") if _ENV_FILE.exists() else ""
        if use_mock_raw:
            data = {**data, "use_mock_data": use_mock_raw}
        return data

    # Environment
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    rate_limit_per_minute: int = Field(default=100, ge=1)
    expensive_request_limit_per_minute: int = Field(default=20, ge=1)

    # LLM Configuration
    openai_api_key: str = Field(default="", description="OpenAI API key (required)")

    @field_validator("openai_api_key", mode="after")
    @classmethod
    def _strip_openai_key(cls, v: str) -> str:
        """Strip whitespace so key from .env (e.g. trailing newline) is not sent to OpenAI."""
        return (v or "").strip()

    anthropic_api_key: str = Field(default="", description="Anthropic API key (optional fallback)")

    # LangSmith Observability (new format)
    langsmith_tracing: bool = False
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_api_key: str = Field(default="", description="LangSmith API key")
    langsmith_project: str = "AgentForge"
    langsmith_workspace_id: str = Field(
        default="", description="LangSmith workspace ID for org-scoped keys"
    )

    # Ghostfolio Configuration
    ghostfolio_base_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    ghostfolio_api_url: str = "http://localhost:3333"
    ghostfolio_access_token: str = Field(default="", description="Ghostfolio access token")
    use_mock_data: bool = True

    @field_validator("use_mock_data", mode="before")
    @classmethod
    def _coerce_use_mock_data(cls, v: Any) -> bool:
        """Ensure env string 'false'/'true' is parsed as bool (env vars are strings)."""
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes")
        return bool(v)

    # External APIs
    yahoo_finance_enabled: bool = True
    coingecko_api_key: str = Field(default="", description="CoinGecko Pro API key")

    # Cache Configuration
    cache_ttl_seconds: int = 300
    redis_url: str | None = None

    # Repository Configuration (for dashboard)
    repo_url: str = Field(
        default="", description="Repository URL (e.g., https://github.com/user/repo)"
    )
    repo_name: str = Field(default="", description="Repository name (e.g., user/repo)")
    repo_branch: str = Field(default="", description="Current branch name")

    workspace_users: dict[str, Workspace] = Field(default_factory=dict, repr=False, max_length=32)
    workspace_id: str | None = None

    @model_validator(mode="after")
    def separate_users(self):
        if self.workspace_id is not None:
            raise ValueError("Workspace identity is assigned by the access middleware")
        if self.workspace_users:
            if not self.api_access_token:
                raise ValueError("Set a distinct owner token first")
            used = {self.api_access_token, self.ghostfolio_access_token}
            for entry in self.workspace_users.values():
                for secret in (entry.access_token, entry.ghostfolio_token):
                    if secret in used:
                        raise ValueError("Provide distinct tokens for each user and service")
                    used.add(secret)
        return self

    # Security
    api_access_token: str = Field(
        default="", repr=False, description="Single-owner API bearer token"
    )
    repo_allowed_roots: str = Field(
        default="", description="Comma-separated permitted local repository roots"
    )
    generated_tool_execution_enabled: bool = False
    generated_tool_image: str = "ghostfolio-generated-tools:local"

    @field_validator("api_access_token")
    @classmethod
    def _validate_access_token(cls, value: str) -> str:
        value = value.strip()
        if value and len(value) < 32:
            raise ValueError("API_ACCESS_TOKEN must contain at least 32 characters")
        return value

    secret_key: str = Field(
        default="change-me-in-production", description="Secret key for sessions"
    )
    cors_origins: str = Field(
        default="http://localhost:3000,http://localhost:5173,http://localhost:8501",
        description="Comma-separated CORS origins. For Railway, add your frontend URL.",
    )
    cors_origin_regex: str | None = Field(
        default=None,
        description="Regex for dynamic origins (e.g. Railway). Set empty to disable.",
    )

    @property
    def model_ready(self) -> bool:
        value = self.openai_api_key.strip().lower()
        return bool(value) and not value.startswith(("your", "sk-your", "replace", "changeme"))

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS origins as a list."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_development(self) -> bool:
        """Check if running in development mode."""
        return self.environment == "development"

    @property
    def is_production(self) -> bool:
        """Check if running in production mode."""
        return self.environment == "production"


@lru_cache
def server_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


current_workspace: ContextVar[Settings | None] = ContextVar("current_workspace", default=None)


def get_settings() -> Settings:
    return current_workspace.get() or server_settings()


get_settings.cache_clear = server_settings.cache_clear
