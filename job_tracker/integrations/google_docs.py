from __future__ import annotations

import re

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

DOC_URL_RE = re.compile(r"/document/d/([a-zA-Z0-9_-]+)")


class DocsRepository:
    def __init__(self, credentials: Credentials) -> None:
        self._credentials = credentials

    def fetch_document_text(self, document_id: str) -> str:
        service = build("docs", "v1", credentials=self._credentials, cache_discovery=False)
        payload = service.documents().get(documentId=document_id).execute()
        return _extract_text_from_document(payload).strip()


def extract_document_id(raw_value: str) -> str:
    cleaned = raw_value.strip()
    if not cleaned:
        raise ValueError("Google Doc URL or document id is required.")

    if "docs.google.com" not in cleaned:
        return cleaned

    match = DOC_URL_RE.search(cleaned)
    if not match:
        raise ValueError("Could not parse Google Doc id from the provided URL.")
    return match.group(1)


def _extract_text_from_document(document: dict) -> str:
    chunks: list[str] = []
    for node in document.get("body", {}).get("content", []):
        _extract_text_node(node, chunks)
    return "".join(chunks)


def _extract_text_node(node: dict, chunks: list[str]) -> None:
    paragraph = node.get("paragraph")
    if paragraph:
        for element in paragraph.get("elements", []):
            text_run = element.get("textRun")
            if text_run:
                chunks.append(text_run.get("content", ""))

    table = node.get("table")
    if table:
        for row in table.get("tableRows", []):
            for cell in row.get("tableCells", []):
                for cell_node in cell.get("content", []):
                    _extract_text_node(cell_node, chunks)

