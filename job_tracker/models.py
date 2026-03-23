from dataclasses import dataclass
from datetime import date


@dataclass
class JobPosting:
    title: str
    company: str
    description: str
    source: str
    link: str
    location: str = ""


@dataclass
class MatchResult:
    score: int
    missing_keywords: list[str]
    rationale: str


@dataclass
class ApplicationRecord:
    date_added: date
    title: str
    company: str
    match_pct: int
    status: str
    method: str
    source: str
    link: str
    notes: str = ""
