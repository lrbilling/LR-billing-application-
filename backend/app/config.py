from pathlib import Path
from dotenv import dotenv_values
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT_DIR = BACKEND_DIR.parent
ENV_FILE_PATH = BACKEND_DIR / ".env"
ROOT_ENV_FILE_PATH = PROJECT_ROOT_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/hotel_billing.db"
    direct_database_url: str = ""
    pg_bin_dir: str = ""
    local_pg_host: str = "127.0.0.1"
    local_pg_port: int = 5432
    local_pg_user: str = "postgres"
    local_pg_password: str = ""
    local_archive_url: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    default_tax_rate: str = "5"

    # Auth settings (used starting Phase 2)
    session_cookie_name: str = "atithi_session"
    session_cookie_secure: bool = False
    session_expire_hours: int = 12
    default_admin_username: str = "admin"
    default_admin_password: str = "password123"
    default_staff_username: str = "staff"
    default_staff_password: str = "password123"

    # Backups & SMTP settings (Phase 4)
    enable_scheduler: bool = True
    backup_dir: str = "./backups"
    backup_keep_count: int = 14
    backup_cron_hour: int = 2
    backup_cron_minute: int = 0

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True
    smtp_timeout_seconds: int = 20
    report_email_to: str = ""
    admin_email_to: str = ""
    auditor_email_to: str = ""
    report_cron_hour: int = 23
    report_cron_minute: int = 0

    # ID autofill (Phase 5)
    tesseract_cmd: str = ""
    id_upload_max_bytes: int = 10 * 1024 * 1024

    # Month-end audit email (runs on the 1st of each month; catches up on startup if missed)
    month_end_cron_hour: int = 9
    month_end_cron_minute: int = 0

    def model_post_init(self, __context) -> None:
        # If backend/.env leaves SMTP fields blank, fall back to non-empty values in project root .env
        # without modifying or overwriting either .env file.
        if not ROOT_ENV_FILE_PATH.exists():
            return
        root_vals = dotenv_values(ROOT_ENV_FILE_PATH)
        fallback_map = {
            "smtp_host": "SMTP_HOST",
            "smtp_user": "SMTP_USER",
            "smtp_password": "SMTP_PASSWORD",
            "smtp_from": "SMTP_FROM",
            "report_email_to": "REPORT_EMAIL_TO",
            "admin_email_to": "ADMIN_EMAIL_TO",
            "auditor_email_to": "AUDITOR_EMAIL_TO",
        }
        for attr, env_key in fallback_map.items():
            if not self._clean(getattr(self, attr, "")):
                candidate = self._clean(str(root_vals.get(env_key) or ""))
                if candidate:
                    object.__setattr__(self, attr, candidate)

    @staticmethod
    def _clean(value: str) -> str:
        return value.strip().strip('"').strip("'").strip()

    @property
    def clean_smtp_host(self) -> str:
        return self._clean(self.smtp_host)

    @property
    def clean_smtp_user(self) -> str:
        return self._clean(self.smtp_user)

    @property
    def clean_smtp_password(self) -> str:
        # Google App Passwords are 16 characters often copied with spaces (e.g. "xxxx xxxx xxxx xxxx").
        return "".join(self._clean(self.smtp_password).split())

    @property
    def clean_smtp_from(self) -> str:
        return self._clean(self.smtp_from) or self.clean_smtp_user

    @property
    def clean_report_email_to(self) -> str:
        return self._clean(self.report_email_to)

    @property
    def resolved_admin_email(self) -> str:
        return (
            self._clean(self.admin_email_to)
            or self.clean_report_email_to
            or self.clean_smtp_user
        )

    @property
    def resolved_auditor_email(self) -> str:
        return self._clean(self.auditor_email_to) or self.clean_report_email_to

    @property
    def smtp_missing_fields(self) -> list[str]:
        missing: list[str] = []
        if not self.clean_smtp_host:
            missing.append("SMTP_HOST")
        if not self.clean_smtp_user:
            missing.append("SMTP_USER")
        if not self.clean_smtp_password:
            missing.append("SMTP_PASSWORD")
        return missing

    @property
    def smtp_configured(self) -> bool:
        return bool(self.clean_smtp_host and self.clean_report_email_to)

    @property
    def smtp_auth_configured(self) -> bool:
        return bool(
            self.clean_smtp_host
            and self.clean_smtp_user
            and self.clean_smtp_password
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def ensure_sqlite_parent_dir(self) -> None:
        if self.database_url.startswith("sqlite:///") and not self.database_url.endswith(":memory:"):
            raw_path = self.database_url.removeprefix("sqlite:///")
            Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def normalize_sqlalchemy_url(url: str) -> str:
    """Normalizes standard postgresql:// or postgres:// URLs to use psycopg v3 driver."""
    clean = (url or "").strip()
    if clean.startswith("postgres://"):
        return "postgresql+psycopg://" + clean[len("postgres://"):]
    if clean.startswith("postgresql://"):
        return "postgresql+psycopg://" + clean[len("postgresql://"):]
    return clean


settings = Settings()
