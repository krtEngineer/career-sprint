import logging
import re
from dataclasses import asdict
from typing import Any

import gspread
from google.oauth2.credentials import Credentials

from job_tracker.models import ApplicationRecord

logger = logging.getLogger(__name__)

SHEET_URL_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9-_]+)")
TRACKER_HEADERS = [
    "date_added",
    "title",
    "company",
    "match_pct",
    "status",
    "method",
    "source",
    "link",
    "notes",
]


class SheetsRepository:
    def __init__(self, credentials: Credentials, worksheet_name: str) -> None:
        self._credentials = credentials
        self._worksheet_name = worksheet_name
        self._spreadsheet_id: str | None = None

    @property
    def spreadsheet_id(self) -> str | None:
        return self._spreadsheet_id

    def use_spreadsheet(self, spreadsheet_id: str) -> None:
        self._spreadsheet_id = spreadsheet_id.strip()

    def create_tracker_spreadsheet(self, title: str = "CareerSprint Tracker") -> str:
        try:
            client = self._get_client()
            spreadsheet = client.create(title)
            self._spreadsheet_id = spreadsheet.id
            self._ensure_headers()
            return self._spreadsheet_id
        except Exception as exc:
            logger.exception("Failed to create tracker spreadsheet: %s", exc)
            raise

    def spreadsheet_url(self) -> str | None:
        if not self._spreadsheet_id:
            return None
        return f"https://docs.google.com/spreadsheets/d/{self._spreadsheet_id}/edit"

    def read_records(self) -> list[dict[str, Any]]:
        try:
            self._ensure_headers()
            worksheet = self._get_worksheet()
            return worksheet.get_all_records()
        except Exception as exc:
            logger.exception("Failed to read records from Google Sheets: %s", exc)
            return []

    def append_record(self, record: ApplicationRecord) -> bool:
        row_data = asdict(record)
        row = [
            str(row_data["date_added"]),
            row_data["title"],
            row_data["company"],
            int(row_data["match_pct"]),
            row_data["status"],
            row_data["method"],
            row_data["source"],
            row_data["link"],
            row_data["notes"],
        ]
        try:
            self._ensure_headers()
            worksheet = self._get_worksheet()
            worksheet.append_row(row)
            return True
        except Exception as exc:
            logger.exception("Failed to append record to Google Sheets: %s", exc)
            return False

    def _get_worksheet(self):
        if not self._spreadsheet_id:
            raise ValueError("No Google Sheet selected for tracker storage.")

        client = self._get_client()
        spreadsheet = client.open_by_key(self._spreadsheet_id)
        try:
            return spreadsheet.worksheet(self._worksheet_name)
        except gspread.WorksheetNotFound:
            return spreadsheet.add_worksheet(title=self._worksheet_name, rows=500, cols=20)

    def _get_client(self) -> gspread.Client:
        return gspread.authorize(self._credentials)

    def _ensure_headers(self) -> None:
        worksheet = self._get_worksheet()
        current_header = worksheet.row_values(1)
        if current_header == TRACKER_HEADERS:
            return
        if not current_header:
            worksheet.append_row(TRACKER_HEADERS, value_input_option="RAW")
            return
        worksheet.update("A1:I1", [TRACKER_HEADERS], value_input_option="RAW")


def extract_spreadsheet_id(raw_value: str) -> str:
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError("Google Sheet URL or spreadsheet id is required.")

    if "docs.google.com" not in cleaned:
        return cleaned

    match = SHEET_URL_RE.search(cleaned)
    if not match:
        raise ValueError("Could not parse Google Sheet id from the provided URL.")
    return match.group(1)
