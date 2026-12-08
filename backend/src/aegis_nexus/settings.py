from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AEGIS_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "AEGIS NEXUS API"
    # Version of the API contract (OpenAPI info.version). 0.16.1-working and 0.16.2-working
    # are database security hardening releases (migrations 0013 and 0014) with byte-identical
    # operations and schemas, so the published contract stays 0.16.0-working;
    # /api/v1/version reports app_version.
    api_contract_version: ClassVar[str] = "0.23.0-working"
    app_version: str = "0.16.2-working"
    document_status: str = "IN REVIEW"
    environment: str = "demo"

    db_host: str = "postgres"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "aegis_nexus"
    db_user: str = "aegis_app"
    db_password_file: Path = Path("/run/secrets/app_db_password")
    db_pool_size: int = Field(default=5, ge=1, le=20)
    db_pool_max_overflow: int = Field(default=5, ge=0, le=20)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)

    session_cookie_name: str = "aegis_session"
    csrf_cookie_name: str = "aegis_csrf"
    session_ttl_minutes: int = Field(default=480, ge=15, le=1440)
    cookie_secure: bool = True
    login_max_attempts: int = Field(default=5, ge=1, le=20)
    login_lock_minutes: int = Field(default=15, ge=1, le=1440)
    password_min_length: int = Field(default=12, ge=12, le=128)
    max_components: int = Field(default=2000, ge=1, le=2000)
    max_dependencies: int = Field(default=10000, ge=1, le=10000)
    import_root: Path = Path("/var/lib/aegis-nexus/import")
    import_max_bytes: int = Field(default=26214400, ge=1, le=26214400)
    import_max_issues: int = Field(default=1000, ge=10, le=5000)
    ml_dataset_quarantine_root: Path = Path("/var/lib/aegis-nexus/ml-quarantine")
    ml_dataset_max_bytes: int = Field(
        default=104857600,
        ge=1,
        le=1073741824,
    )
    # Profiling limits sized for the 512 MiB API container: 250k rows x 20 columns
    # with a 500k distinct budget peaks at about +135 MiB (measured).
    ml_profile_max_rows: int = Field(default=250_000, ge=1, le=1_000_000)
    ml_profile_distinct_budget: int = Field(default=500_000, ge=1_000, le=5_000_000)
    ml_profile_max_concurrent_jobs: int = Field(default=1, ge=1, le=4)
    ml_profile_job_stale_minutes: int = Field(default=30, ge=5, le=1440)
    # Optional HMAC key for finding fingerprints. Without it fingerprints are not stored.
    ml_fingerprint_key_file: Path | None = None

    # V14.6b prepare worker. Disabled by default: with the flag off, prepare jobs
    # cannot be enqueued and the worker process exits without touching the database.
    # Limits come from the Stage 2A server benchmark (docs/v14_6b/BENCHMARK.md section 5).
    ml_worker_enabled: bool = False
    ml_worker_max_rows: int = Field(default=50_000, ge=1, le=50_000)
    ml_worker_timeout_seconds: int = Field(default=600, ge=10, le=600)
    ml_worker_lease_seconds: int = Field(default=120, ge=30, le=900)
    ml_worker_heartbeat_seconds: int = Field(default=30, ge=5, le=300)
    ml_worker_poll_seconds: int = Field(default=10, ge=1, le=300)
    # HMAC key ordering groups for the split (>= 32 bytes); only the worker reads it.
    ml_split_key_file: Path | None = None
    # Non-secret SHA-256 identifier of the split key (Stage 2C, C0.7), written to .env by
    # scripts/v14_6b_worker_activate.sh --prepare. The API pins it in every prepare-job
    # config and refuses to enqueue without a valid one (fail-closed); the API never
    # receives the key itself. The worker compares it with the ID of its key at start.
    ml_split_key_id: str | None = None
    # Issue #93: experimental training on an external dataset version (holder of experimental_ml only).
    # Disabled by default; the database switch ml_external_training_switch (operator only) is a second,
    # independent stage. With this flag off the API refuses to enqueue and the worker claims no run.
    ml_external_training_enabled: bool = False

    # Experimental LLM draft of an import batch (text -> graph draft). Disabled by default.
    # Only a locally deployed model server is allowed (see llm_draft.assert_local_endpoint):
    # no external API, no data leaves the perimeter. The draft is never persisted by this
    # feature; a human reviews it and uploads it through the regular import workflow.
    llm_draft_enabled: bool = False
    llm_base_url: str = "http://ollama:11434"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_timeout_seconds: int = Field(default=180, ge=5, le=600)
    llm_max_input_chars: int = Field(default=12000, ge=500, le=50000)
    # Drafts run in a single in-process worker; at most this many may wait or run at once.
    llm_max_active_jobs: int = Field(default=3, ge=1, le=20)
    llm_job_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    # Advisory lock file that keeps the in-memory draft queue to one API process.
    llm_lock_path: Path | None = None
    # Experimental local LLM explanation of a simulation result (issue #84). Disabled by default.
    # Same local-only model server, model, timeout and job limits as the draft; the model only
    # selects statements over server-extracted facts (docs/llm_explain/DESIGN.md).
    llm_explain_enabled: bool = False
    # Financial facts (FIN-1.0 block `financial`) in the explanation; off by default (docs/llm_explain/DESIGN.md).
    llm_explain_financial_enabled: bool = False

    def ml_split_key_id_value(self) -> str | None:
        """The configured split key ID when it is exactly 64 lowercase hex characters, else None."""
        from aegis_nexus.ml_prepare.split import is_split_key_id

        value = self.ml_split_key_id
        return value if is_split_key_id(value) else None

    @property
    def ml_worker_ready(self) -> bool:
        """Prepare jobs can be enqueued: the flag is on and a valid split key ID is configured."""
        return self.ml_worker_enabled and self.ml_split_key_id_value() is not None

    def ml_split_key(self) -> bytes:
        if self.ml_split_key_file is None:
            raise RuntimeError("ML split key file is not configured")
        try:
            key = self.ml_split_key_file.read_bytes().strip()
        except OSError as exc:
            raise RuntimeError("ML split key file is unavailable") from exc
        if len(key) < 32:
            raise RuntimeError("ML split key must contain at least 32 bytes")
        return key

    def ml_fingerprint_key(self) -> bytes | None:
        if self.ml_fingerprint_key_file is None:
            return None
        try:
            key = self.ml_fingerprint_key_file.read_bytes().strip()
        except OSError as exc:
            raise RuntimeError("ML fingerprint key file is unavailable") from exc
        if len(key) < 32:
            raise RuntimeError("ML fingerprint key must contain at least 32 bytes")
        return key

    def database_url(self) -> URL:
        try:
            password = self.db_password_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError("database password file is unavailable") from exc
        if not password:
            raise RuntimeError("database password file is empty")
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

