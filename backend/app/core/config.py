"""Centralized environment-backed application settings."""

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or ``.env``."""

    app_name: str = "Arbor"
    environment: str = "development"
    chroma_path: str = "./.data/chroma"
    chroma_collection: str = "arbor_evidence"
    mongodb_uri: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_MONGODB_URI", "MONGODB_URI"),
    )
    mongodb_database: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_MONGODB_DATABASE", "MONGODB_DATABASE"),
    )
    embedding_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias=AliasChoices("ARBOR_EMBEDDING_BASE_URL", "EMBEDDING_BASE_URL"),
    )
    embedding_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_EMBEDDING_MODEL", "EMBEDDING_MODEL"),
    )
    embedding_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_EMBEDDING_API_KEY", "EMBEDDING_API_KEY"),
    )
    embedding_dimensions: int | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ARBOR_EMBEDDING_DIMENSIONS", "EMBEDDING_DIMENSIONS"
        ),
    )
    evidence_chunk_size: int = 800
    evidence_chunk_overlap: int = 120
    evidence_top_k: int = 8

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )


settings = Settings()
