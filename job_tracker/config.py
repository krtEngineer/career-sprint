import os
from dataclasses import dataclass


class ConfigError(ValueError):
    """Raised when required configuration values are missing."""


@dataclass(frozen=True)
class AppConfig:
    google_oauth_client_id: str
    google_oauth_client_secret: str
    google_oauth_redirect_uri: str
    google_worksheet_name: str
    gemini_api_key: str
    default_query: str
    default_location: str
    default_limit: int
    app_log_level: str


def load_config() -> AppConfig:
    oauth_client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    oauth_client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    oauth_redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
    worksheet = os.getenv("GOOGLE_SHEETS_WORKSHEET", "job_tracker").strip()

    if not oauth_client_id:
        raise ConfigError("GOOGLE_OAUTH_CLIENT_ID is required.")
    if not oauth_client_secret:
        raise ConfigError("GOOGLE_OAUTH_CLIENT_SECRET is required.")
    if not oauth_redirect_uri:
        raise ConfigError("GOOGLE_OAUTH_REDIRECT_URI is required.")
    if not worksheet:
        raise ConfigError("GOOGLE_SHEETS_WORKSHEET is required.")

    try:
        default_limit = int(os.getenv("JOB_SEARCH_LIMIT", "25"))
    except ValueError as exc:
        raise ConfigError("JOB_SEARCH_LIMIT must be a valid integer.") from exc

    if default_limit < 1:
        raise ConfigError("JOB_SEARCH_LIMIT must be >= 1.")

    return AppConfig(
        google_oauth_client_id=oauth_client_id,
        google_oauth_client_secret=oauth_client_secret,
        google_oauth_redirect_uri=oauth_redirect_uri,
        google_worksheet_name=worksheet,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        default_query=os.getenv("JOB_SEARCH_QUERY", "Machine Learning Engineer").strip(),
        default_location=os.getenv("JOB_SEARCH_LOCATION", "Remote").strip(),
        default_limit=default_limit,
        app_log_level=os.getenv("APP_LOG_LEVEL", "INFO").strip().upper(),
    )
