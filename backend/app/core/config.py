"""Centralized environment-backed application settings."""

from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

VOYAGE_EMBEDDINGS_BASE_URL = "https://api.voyageai.com/v1"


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
    llm_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias=AliasChoices("ARBOR_LLM_BASE_URL", "LLM_BASE_URL"),
    )
    llm_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_LLM_MODEL", "LLM_MODEL"),
    )
    llm_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("ARBOR_LLM_API_KEY", "LLM_API_KEY"),
    )
    tavily_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("TAVILY_API_KEY", "ARBOR_TAVILY_API_KEY"),
    )
    embedding_provider: Literal["voyage"] = Field(
        default="voyage",
        validation_alias=AliasChoices("ARBOR_EMBEDDING_PROVIDER"),
    )
    embedding_model: str = Field(
        default="voyage-4-lite",
        validation_alias=AliasChoices("ARBOR_EMBEDDING_MODEL"),
    )
    embedding_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ARBOR_EMBEDDING_API_KEY", "VOYAGE_API_KEY"
        ),
    )
    embedding_dimensions: int = Field(
        default=1024,
        gt=0,
        validation_alias=AliasChoices(
            "ARBOR_EMBEDDING_DIMENSIONS"
        ),
    )
    embedding_timeout_seconds: float = Field(
        default=120.0,
        gt=0,
        validation_alias=AliasChoices(
            "ARBOR_EMBEDDING_TIMEOUT_SECONDS", "EMBEDDING_TIMEOUT_SECONDS"
        ),
    )
    embedding_batch_size: int = Field(
        default=32,
        ge=1,
        validation_alias=AliasChoices(
            "ARBOR_EMBEDDING_BATCH_SIZE", "EMBEDDING_BATCH_SIZE"
        ),
    )
    # Bound per-source indexing volume and hosted embedding cost.
    max_chunks_per_source: int = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices(
            "ARBOR_MAX_CHUNKS_PER_SOURCE", "MAX_CHUNKS_PER_SOURCE"
        ),
    )
    # Comma-separated browser origins allowed to call the API cross-origin.
    cors_origins: str = Field(
        default="https://agentic-research-assistant-khaki.vercel.app",
        validation_alias=AliasChoices("ARBOR_CORS_ORIGINS"),
    )
    # Firebase project whose ID tokens the API accepts (public identifier).
    firebase_project_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ARBOR_FIREBASE_PROJECT_ID", "FIREBASE_PROJECT_ID"
        ),
    )
    # One-time claim of sessions created before authentication existed. Both
    # must be set; the claim runs only for this verified Google account and
    # only for unowned sessions created before the cutoff.
    legacy_owner_email: str | None = Field(
        default=None, validation_alias=AliasChoices("ARBOR_LEGACY_OWNER_EMAIL")
    )
    legacy_claim_before: datetime | None = Field(
        default=None, validation_alias=AliasChoices("ARBOR_LEGACY_CLAIM_BEFORE")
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
