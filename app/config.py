from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

