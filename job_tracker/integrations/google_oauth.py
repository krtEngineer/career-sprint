from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/documents.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str


def build_authorization_url(config: GoogleOAuthConfig) -> tuple[str, str]:
    flow = _build_flow(config=config)
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return authorization_url, state


def exchange_code_for_token_info(
    config: GoogleOAuthConfig,
    code: str,
    expected_state: str,
    actual_state: str,
) -> dict[str, Any]:
    if not expected_state:
        raise ValueError("OAuth state was not initialized for this session.")
    if expected_state != actual_state:
        raise ValueError("OAuth state mismatch. Please retry sign-in.")

    flow = _build_flow(config=config, state=expected_state)
    flow.fetch_token(code=code)
    return _credentials_to_dict(flow.credentials)


def build_valid_credentials(token_info: dict[str, Any]) -> tuple[Credentials, dict[str, Any]]:
    credentials = Credentials.from_authorized_user_info(token_info, scopes=GOOGLE_SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    return credentials, _credentials_to_dict(credentials)


def _build_flow(config: GoogleOAuthConfig, state: str | None = None) -> Flow:
    client_config = {
        "web": {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "auth_uri": GOOGLE_AUTH_URI,
            "token_uri": GOOGLE_TOKEN_URI,
        }
    }
    flow = Flow.from_client_config(
        client_config=client_config,
        scopes=GOOGLE_SCOPES,
        state=state,
    )
    flow.redirect_uri = config.redirect_uri
    return flow


def _credentials_to_dict(credentials: Credentials) -> dict[str, Any]:
    expiry = None
    if credentials.expiry is not None:
        expiry = credentials.expiry.isoformat()

    return {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": credentials.scopes,
        "expiry": _normalize_expiry(expiry),
    }


def _normalize_expiry(expiry: str | None) -> str | None:
    if not expiry:
        return None
    try:
        return datetime.fromisoformat(expiry).isoformat()
    except ValueError:
        return None

