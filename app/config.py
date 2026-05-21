from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_csv_setting(raw_value: str) -> list[str]:
    """Parse comma-separated configuration values into a normalized list.

    Args:
        raw_value: Raw comma-separated value from configuration.

    Returns:
        list[str]: Ordered list of non-empty trimmed tokens.
    """
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def _parse_origins_setting(raw_value: str) -> list[str]:
    """Parse allowed origins and preserve wildcard semantics.

    Args:
        raw_value: Raw allowed-origins setting from configuration.

    Returns:
        list[str]: Valid origin list, defaulting to wildcard when empty.
    """
    parsed = _parse_csv_setting(raw_value)
    return parsed if parsed else ["*"]


class Settings(BaseSettings):
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4.1", alias="OPENAI_MODEL")
    openai_judge_model: str | None = Field(default=None, alias="OPENAI_JUDGE_MODEL")
    debug_errors: bool = Field(default=True, alias="DEBUG_ERRORS")
    skip_ssl_verify: bool = Field(default=True, alias="SKIP_SSL_VERIFY")
    openai_timeout_seconds: float = Field(default=30.0, alias="OPENAI_TIMEOUT_SECONDS")
    default_learning_area: str = Field(default="general", alias="DEFAULT_LEARNING_AREA")
    default_count: int = Field(default=5, alias="DEFAULT_QUESTION_COUNT")
    max_count: int = Field(default=10, alias="MAX_QUESTION_COUNT")
    sqlite_path: str = Field(default="data/tutor_agent.sqlite3", alias="SQLITE_PATH")
    mcp_calculator_command: str = Field(
        default='{sys.executable} -m app.mcp_server.calculator_server',
        alias="MCP_CALCULATOR_COMMAND",
    )
    mcp_calculator_timeout_seconds: float = Field(
        default=5.0,
        alias="MCP_CALCULATOR_TIMEOUT_SECONDS",
    )
    cors_allow_origins: str = Field(default="*", alias="CORS_ALLOW_ORIGINS")
    cors_allow_methods: str = Field(default="GET,POST,OPTIONS", alias="CORS_ALLOW_METHODS")
    cors_allow_headers: str = Field(default="*", alias="CORS_ALLOW_HEADERS")
    cors_allow_credentials: bool = Field(default=False, alias="CORS_ALLOW_CREDENTIALS")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings loaded from environment variables.

    Returns:
        Settings: Cached settings instance.
    """
    return Settings()


def get_cors_allow_origins(settings: Settings) -> list[str]:
    """Build the CORS allow-origins list from settings.

    Args:
        settings: Application settings instance.

    Returns:
        list[str]: List of allowed origins.
    """
    return _parse_origins_setting(settings.cors_allow_origins)


def get_cors_allow_methods(settings: Settings) -> list[str]:
    """Build the CORS allow-methods list from settings.

    Args:
        settings: Application settings instance.

    Returns:
        list[str]: List of allowed HTTP methods.
    """
    return _parse_csv_setting(settings.cors_allow_methods)


def get_cors_allow_headers(settings: Settings) -> list[str]:
    """Build the CORS allow-headers list from settings.

    Args:
        settings: Application settings instance.

    Returns:
        list[str]: List of allowed HTTP headers.
    """
    return _parse_origins_setting(settings.cors_allow_headers)


