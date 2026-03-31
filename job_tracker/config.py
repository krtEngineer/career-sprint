import os
from dataclasses import dataclass


class ConfigError(ValueError):
    """Raised when required configuration values are missing."""


@dataclass(frozen=True)
class AppConfig:
    google_service_account_file: str
    google_sheet_id: str
    google_worksheet_name: str
    gemini_api_key: str
    default_query: str
    default_location: str
    default_limit: int
    app_log_level: str


def load_config() -> AppConfig:
    sheet_id = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    worksheet = os.getenv("GOOGLE_SHEETS_WORKSHEET", "job_tracker").strip()
    service_account_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()

    if not service_account_file:
        raise ConfigError("GOOGLE_SERVICE_ACCOUNT_FILE is required.")
    if not sheet_id:
        raise ConfigError("GOOGLE_SHEETS_SPREADSHEET_ID is required.")
    if not worksheet:
        raise ConfigError("GOOGLE_SHEETS_WORKSHEET is required.")

    try:
        default_limit = int(os.getenv("JOB_SEARCH_LIMIT", "25"))
    except ValueError as exc:
        raise ConfigError("JOB_SEARCH_LIMIT must be a valid integer.") from exc

    if default_limit < 1:
        raise ConfigError("JOB_SEARCH_LIMIT must be >= 1.")

    return AppConfig(
        google_service_account_file=service_account_file,
        google_sheet_id=sheet_id,
        google_worksheet_name=worksheet,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        default_query=os.getenv("JOB_SEARCH_QUERY", "Machine Learning Engineer").strip(),
        default_location=os.getenv("JOB_SEARCH_LOCATION", "Remote").strip(),
        default_limit=default_limit,
        app_log_level=os.getenv("APP_LOG_LEVEL", "INFO").strip().upper(),
    )
