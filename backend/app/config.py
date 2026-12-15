from datetime import date
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env", extra="ignore"
    )
    dataset_seed: int = 42
    dataset_reference_date: date = date(2026, 10, 1)
    app_env: str = "development"
    postgres_user: str = "supplylens"
    postgres_password: SecretStr
    postgres_db: str = "supplylens"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    analytics_db_user: str = "supplylens_analyst"
    analytics_db_password: SecretStr | None = None
    neo4j_password: SecretStr
    neo4j_port: int = Field(default=7687, ge=1, le=65535)
    neo4j_host: str = "127.0.0.1"
    neo4j_database: str = "neo4j"
    neo4j_projection_id: str = "supplylens-main"
    neo4j_batch_size: int = Field(default=500, ge=1, le=1000)
    neo4j_sync_timeout: float = Field(default=30, gt=0, le=120)
    request_timeout: int = Field(default=4, ge=2, le=60)
    evidence_context_budget_tokens: int = Field(default=6000, ge=1000, le=12000)
    llm_provider: str = ""
    groq_api_key: SecretStr | None = None
    groq_free_tier_confirmed: bool = False
    groq_model: str = "openai/gpt-oss-20b"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    admin_mutations_enabled: bool = False
    admin_mutation_token: SecretStr | None = None
    auth_enabled: bool = False
    viewer_token: SecretStr | None = None
    analyst_token: SecretStr | None = None
    operator_token: SecretStr | None = None
    authorized_scope: str = "LOCAL_DEMO"
    requests_per_minute: int = Field(default=120, ge=1, le=10000)
    max_request_bytes: int = Field(default=11_000_000, ge=1024)

    @field_validator("analytics_db_user", mode="before")
    @classmethod
    def default_blank_analytics_user(cls, value: str | None) -> str:
        return value or "supplylens_analyst"

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def analytics_database_url(self) -> URL | None:
        """Separate least-privilege connection; never falls back to the app role."""
        if self.analytics_db_password is None or not self.analytics_db_password.get_secret_value():
            return None
        return URL.create(
            "postgresql+psycopg",
            username=self.analytics_db_user,
            password=self.analytics_db_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
