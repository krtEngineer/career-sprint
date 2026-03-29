import logging
from dataclasses import asdict
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from job_tracker.models import ApplicationRecord

logger = logging.getLogger(__name__)


class SheetsRepository:
    def __init__(self, service_account_file: str, spreadsheet_id: str, worksheet_name: str) -> None:
        self._service_account_file = service_account_file
        self._spreadsheet_id = spreadsheet_id
        self._worksheet_name = worksheet_name

    def read_records(self) -> list[dict[str, Any]]:
        try:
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
            worksheet = self._get_worksheet()
            worksheet.append_row(row)
            return True
        except Exception as exc:
            logger.exception("Failed to append record to Google Sheets: %s", exc)
            return False

    def _get_worksheet(self):
        scope = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.readonly",
        ]
        credentials = Credentials.from_service_account_file(
            self._service_account_file,
            scopes=scope,
        )
        client = gspread.authorize(credentials)
        spreadsheet = client.open_by_key(self._spreadsheet_id)
        return spreadsheet.worksheet(self._worksheet_name)
