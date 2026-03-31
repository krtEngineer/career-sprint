import logging
from typing import Any

from job_tracker.models import JobPosting

logger = logging.getLogger(__name__)

try:
    from jobspy import scrape_jobs
    _jobspy_import_error = None
except Exception as exc:  # pragma: no cover - import guard for local setup differences
    scrape_jobs = None
    _jobspy_import_error = exc


class ScrapingEngine:
    def search_jobs(self, query: str, location: str, limit: int = 25) -> list[JobPosting]:
        if not query.strip():
            logger.warning("Search skipped because query is empty.")
            return []

        if scrape_jobs is None:
            logger.error("python-jobspy import failed; returning empty results: %s", _jobspy_import_error)
            return []

        try:
            logger.info("Running scrape for query='%s', location='%s', limit=%s", query, location, limit)
            jobs_df = scrape_jobs(
                site_name=["linkedin", "indeed", "glassdoor", "zip_recruiter"],
                search_term=query,
                location=location,
                results_wanted=limit,
                hours_old=168,
            )
            return [self._to_job_posting(row) for row in jobs_df.to_dict("records")]
        except Exception as exc:
            logger.exception("Scraping failed due to upstream or network error: %s", exc)
            return []

    @staticmethod
    def _to_job_posting(row: dict[str, Any]) -> JobPosting:
        return JobPosting(
            title=str(row.get("title", "") or "").strip(),
            company=str(row.get("company", "") or "").strip(),
            description=str(row.get("description", "") or "").strip(),
            source=str(row.get("site", "") or "").strip(),
            link=str(row.get("job_url", "") or "").strip(),
            location=str(row.get("location", "") or "").strip(),
        )
