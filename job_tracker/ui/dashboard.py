import logging
from datetime import date

import pandas as pd
import streamlit as st

from job_tracker.config import ConfigError, load_config
from job_tracker.matching.scorer import MatchingService
from job_tracker.models import ApplicationRecord
from job_tracker.scraping.engine import ScrapingEngine
from job_tracker.storage.sheets_repository import SheetsRepository

logger = logging.getLogger(__name__)


def run_dashboard() -> None:
    st.set_page_config(page_title="Job Tracker", layout="wide")
    st.title("AI Job Tracker")
    st.caption("Local-first job search workflow with Streamlit + Google Sheets")

    try:
        config = load_config()
    except ConfigError as exc:
        st.error(f"Configuration error: {exc}")
        logger.exception("Invalid configuration; dashboard cannot start: %s", exc)
        return
    except Exception as exc:
        st.error("Unexpected error while loading configuration.")
        logger.exception("Unexpected configuration failure: %s", exc)
        return

    scraper = ScrapingEngine()
    matcher = MatchingService(gemini_api_key=config.gemini_api_key)
    sheets = SheetsRepository(
        service_account_file=config.google_service_account_file,
        spreadsheet_id=config.google_sheet_id,
        worksheet_name=config.google_worksheet_name,
    )

    with st.sidebar:
        st.header("Search Controls")
        query = st.text_input("Job title", value=config.default_query)
        location = st.text_input("Location", value=config.default_location)
        limit = st.slider("Result limit", min_value=5, max_value=100, value=config.default_limit, step=5)
        resume_text = st.text_area(
            "Resume text",
            height=180,
            placeholder="Paste your resume text to enable match scoring.",
        )
        run_search = st.button("Search Jobs", use_container_width=True)

    tab_discovery, tab_tracker = st.tabs(["Job Discovery", "My Tracker"])

    with tab_discovery:
        st.subheader("Discovery Results")
        if run_search:
            with st.spinner("Searching jobs and scoring relevance..."):
                jobs = scraper.search_jobs(query=query, location=location, limit=limit)

            if not jobs:
                st.warning("No jobs found. Review filters or check logs for scraping failures.")
                return

            rows = []
            for job in jobs:
                match = matcher.score(resume_text=resume_text, job_description=job.description)
                rows.append(
                    {
                        "title": job.title,
                        "company": job.company,
                        "location": job.location,
                        "source": job.source,
                        "match_pct": match.score,
                        "missing_keywords": ", ".join(match.missing_keywords),
                        "link": job.link,
                    }
                )

            result_df = pd.DataFrame(rows).sort_values(by="match_pct", ascending=False)
            st.dataframe(result_df, use_container_width=True)

            selected_index = st.number_input(
                "Row index to add to tracker",
                min_value=0,
                max_value=max(len(result_df) - 1, 0),
                value=0,
            )
            method = st.selectbox("Application method", ["Direct", "Referral"])
            notes = st.text_input("Notes", value="")

            if st.button("Add Selected Job To Tracker"):
                selected = result_df.iloc[int(selected_index)]
                record = ApplicationRecord(
                    date_added=date.today(),
                    title=str(selected["title"]),
                    company=str(selected["company"]),
                    match_pct=int(selected["match_pct"]),
                    status="To Apply",
                    method=method,
                    source=str(selected["source"]),
                    link=str(selected["link"]),
                    notes=notes,
                )
                inserted = sheets.append_record(record)
                if inserted:
                    st.success("Added job to tracker.")
                else:
                    st.error("Could not write to tracker sheet. Check logs and credentials.")

    with tab_tracker:
        st.subheader("Tracked Applications")
        records = sheets.read_records()
        if not records:
            st.info("No records available or sheet is unreachable.")
        else:
            df = pd.DataFrame(records)
            st.dataframe(df, use_container_width=True)
