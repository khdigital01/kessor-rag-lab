"""Central configuration for rag-api, rag-worker and rag-scheduler.

Every secret can be supplied either directly (FOO) or as a file path (FOO_FILE), which is how
Docker secrets are mounted in production (/run/secrets/...).
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SECRET_FIELDS = (
    "db_password",
    "redis_password",
    "s3_secret_key",
    "s3_access_key",
    "oidc_client_secret",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False, extra="ignore")

    environment: str = Field(default="development", alias="APP_ENV")
    service_name: str = Field(default="rag-api", alias="SERVICE_NAME")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    public_base_url: str = Field(default="http://localhost:18080", alias="PUBLIC_BASE_URL")

    # PostgreSQL: each process connects with its own role (rag_app, rag_worker, rag_migrator).
    db_host: str = Field(default="rag-postgres", alias="DB_HOST")
    db_port: int = Field(default=5432, alias="DB_PORT")
    db_name: str = Field(default="rag", alias="DB_NAME")
    db_user: str = Field(default="rag_app", alias="DB_USER")
    db_password: str = Field(default="", alias="DB_PASSWORD")
    db_pool_size: int = Field(default=10, alias="DB_POOL_SIZE")
    db_statement_timeout_ms: int = Field(default=30000, alias="DB_STATEMENT_TIMEOUT_MS")

    redis_host: str = Field(default="rag-redis", alias="REDIS_HOST")
    redis_port: int = Field(default=6379, alias="REDIS_PORT")
    redis_password: str = Field(default="", alias="REDIS_PASSWORD")

    s3_endpoint_url: str = Field(default="http://rag-storage:8333", alias="S3_ENDPOINT_URL")
    s3_region: str = Field(default="us-east-1", alias="S3_REGION")
    s3_access_key: str = Field(default="", alias="S3_ACCESS_KEY")
    s3_secret_key: str = Field(default="", alias="S3_SECRET_KEY")
    s3_bucket: str = Field(default="askbase-documents", alias="S3_BUCKET")
    s3_verify_tls: bool = Field(default=True, alias="S3_VERIFY_TLS")

    # OIDC (Keycloak in development, company SSO in production).
    oidc_issuer: str = Field(default="http://localhost:18080/auth/realms/askbase", alias="OIDC_ISSUER")
    oidc_internal_base: str = Field(default="http://rag-keycloak:8080/auth/realms/askbase", alias="OIDC_INTERNAL_BASE")
    oidc_client_id: str = Field(default="rag-web", alias="OIDC_CLIENT_ID")
    oidc_client_secret: str = Field(default="", alias="OIDC_CLIENT_SECRET")
    oidc_audience: str = Field(default="rag-api", alias="OIDC_AUDIENCE")
    oidc_allowed_azp: str = Field(default="rag-web,rag-cli", alias="OIDC_ALLOWED_AZP")
    auth_sync_roles_from_idp: bool = Field(default=True, alias="AUTH_SYNC_ROLES_FROM_IDP")
    # Sign-in methods. Local username/password accounts are the default until company SSO is
    # available; the OIDC SSO flow stays implemented and is switched on with AUTH_SSO_ENABLED.
    auth_local_enabled: bool = Field(default=True, alias="AUTH_LOCAL_ENABLED")
    auth_sso_enabled: bool = Field(default=False, alias="AUTH_SSO_ENABLED")
    sso_label: str = Field(default="Company SSO", alias="SSO_LABEL")
    login_max_failures: int = Field(default=5, alias="LOGIN_MAX_FAILURES")
    login_lockout_s: int = Field(default=900, alias="LOGIN_LOCKOUT_S")
    default_org_slug: str = Field(default="main", alias="DEFAULT_ORG_SLUG")
    default_org_name: str = Field(default="Main Organization", alias="DEFAULT_ORG_NAME")
    session_ttl_s: int = Field(default=8 * 3600, alias="SESSION_TTL_S")
    session_idle_s: int = Field(default=3600, alias="SESSION_IDLE_S")

    embedding_url: str = Field(default="http://rag-embedding:8001", alias="EMBEDDING_URL")
    embed_model_key: str = Field(default="bge-m3", alias="EMBED_MODEL_KEY")
    embed_batch_size: int = Field(default=16, alias="EMBED_BATCH_SIZE")
    embed_timeout_s: int = Field(default=300, alias="EMBED_TIMEOUT_S")
    tokenizer_dir: str = Field(default="/models/tokenizers/bge-m3", alias="TOKENIZER_DIR")

    clamav_host: str = Field(default="rag-clamav", alias="CLAMAV_HOST")
    clamav_port: int = Field(default=3310, alias="CLAMAV_PORT")
    clamav_timeout_s: int = Field(default=120, alias="CLAMAV_TIMEOUT_S")
    malware_scan_required: bool = Field(default=True, alias="MALWARE_SCAN_REQUIRED")

    max_upload_mb: int = Field(default=25, alias="MAX_UPLOAD_MB")
    max_pdf_pages: int = Field(default=1000, alias="MAX_PDF_PAGES")
    max_ocr_pages: int = Field(default=50, alias="MAX_OCR_PAGES")
    ocr_enabled: bool = Field(default=True, alias="OCR_ENABLED")
    ocr_languages: str = Field(default="eng+khm", alias="OCR_LANGUAGES")
    parser_timeout_s: int = Field(default=300, alias="PARSER_TIMEOUT_S")
    parser_memory_mb: int = Field(default=1536, alias="PARSER_MEMORY_MB")
    max_spreadsheet_cells: int = Field(default=500_000, alias="MAX_SPREADSHEET_CELLS")
    max_zip_uncompressed_mb: int = Field(default=200, alias="MAX_ZIP_UNCOMPRESSED_MB")
    max_zip_ratio: int = Field(default=100, alias="MAX_ZIP_RATIO")

    search_vector_candidates: int = Field(default=30, alias="SEARCH_VECTOR_CANDIDATES")
    search_keyword_candidates: int = Field(default=30, alias="SEARCH_KEYWORD_CANDIDATES")
    search_final_k: int = Field(default=10, alias="SEARCH_FINAL_K")
    search_rrf_k: int = Field(default=60, alias="SEARCH_RRF_K")
    hnsw_ef_search: int = Field(default=100, alias="HNSW_EF_SEARCH")

    rate_limit_search_per_min: int = Field(default=120, alias="RATE_LIMIT_SEARCH_PER_MIN")
    rate_limit_upload_per_min: int = Field(default=30, alias="RATE_LIMIT_UPLOAD_PER_MIN")
    rate_limit_login_per_min: int = Field(default=30, alias="RATE_LIMIT_LOGIN_PER_MIN")

    document_purge_after_days: int = Field(default=30, alias="DOCUMENT_PURGE_AFTER_DAYS")
    search_log_retention_days: int = Field(default=180, alias="SEARCH_LOG_RETENTION_DAYS")
    audit_retention_days: int = Field(default=730, alias="AUDIT_RETENTION_DAYS")

    connector_allowed_hosts: str = Field(default="", alias="CONNECTOR_ALLOWED_HOSTS")
    connector_allow_private_networks: bool = Field(default=False, alias="CONNECTOR_ALLOW_PRIVATE_NETWORKS")
    connector_fixture_dir: str = Field(default="/app/fixtures/connectors", alias="CONNECTOR_FIXTURE_DIR")

    otel_endpoint: str = Field(default="", alias="OTEL_EXPORTER_OTLP_ENDPOINT")

    @model_validator(mode="before")
    @classmethod
    def _load_secret_files(cls, values: dict) -> dict:
        for field in SECRET_FIELDS:
            env_name = field.upper()
            file_path = os.getenv(f"{env_name}_FILE")
            if file_path and Path(file_path).exists():
                values[env_name] = Path(file_path).read_text().strip()
        return values

    # ---- derived values -------------------------------------------------
    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{quote(self.db_user)}:{quote(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    def redis_url(self, db: int = 0) -> str:
        auth = f":{quote(self.redis_password)}@" if self.redis_password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{db}"

    @property
    def cookie_secure(self) -> bool:
        return self.public_base_url.startswith("https://")

    @property
    def allowed_azp(self) -> set[str]:
        return {x.strip() for x in self.oidc_allowed_azp.split(",") if x.strip()}

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
