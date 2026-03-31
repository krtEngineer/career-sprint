import logging
import math
from datetime import date

import pandas as pd
import streamlit as st

from job_tracker.config import ConfigError, load_config
from job_tracker.integrations.google_docs import DocsRepository, extract_document_id
from job_tracker.integrations.google_oauth import (
    GoogleOAuthConfig,
    build_authorization_url,
    build_valid_credentials,
    exchange_code_for_token_info,
)
from job_tracker.matching.scorer import MatchingService
from job_tracker.models import ApplicationRecord
from job_tracker.scraping.engine import ScrapingEngine
from job_tracker.storage.sheets_repository import SheetsRepository, extract_spreadsheet_id

logger = logging.getLogger(__name__)
PAGE_SIZE = 10
REMOTE_FILTER_OPTIONS = ["All jobs", "Remote only", "Exclude remote jobs"]
LOCATION_SORT_OPTIONS = ["Best match", "Location A-Z", "Location Z-A"]
LOCATION_OPTIONS = ["Remote", "United States", "India", "United Kingdom", "Custom"]


def run_dashboard() -> None:
    st.set_page_config(page_title="CareerSprint", page_icon="🚀", layout="wide")
    _apply_minimal_streamlit_chrome()
    st.title("CareerSprint")
    st.caption("Turn your resume into ranked job matches and track every application in one place.")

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

    _initialize_state(config.default_query, config.default_location, config.default_limit)
    oauth_config = GoogleOAuthConfig(
        client_id=config.google_oauth_client_id,
        client_secret=config.google_oauth_client_secret,
        redirect_uri=config.google_oauth_redirect_uri,
    )
    auth_url = _build_google_connect_link(oauth_config)

    _handle_oauth_callback(oauth_config)
    token_info = st.session_state.get("google_token_info")
    credentials = None
    oauth_error_message = ""
    try:
        if token_info:
            credentials, refreshed_token_info = build_valid_credentials(token_info)
            st.session_state["google_token_info"] = refreshed_token_info
    except Exception as exc:
        logger.exception("Failed to build Google OAuth credentials: %s", exc)
        st.session_state.pop("google_token_info", None)
        oauth_error_message = "Google authorization has expired. Please grant access again."

    scraper = ScrapingEngine()
    matcher = MatchingService(gemini_api_key=config.gemini_api_key)
    docs_repo = DocsRepository(credentials=credentials) if credentials else None
    sheets_repo = (
        SheetsRepository(credentials=credentials, worksheet_name=config.google_worksheet_name)
        if credentials
        else None
    )
    load_resume_clicked = False
    use_sheet_clicked = False
    create_sheet_clicked = False
    disconnect_clicked = False

    with st.sidebar:
        st.header("Google Access")
        if credentials:
            st.success("Connected to Google")
        else:
            st.warning("Google access required for resume + tracker sync.")
            st.link_button("Grant Google Docs + Sheets access", auth_url, use_container_width=True)
            if oauth_error_message:
                st.caption(oauth_error_message)

        resume_doc_input = st.text_input(
            "Resume Google Doc URL or id",
            value=st.session_state.get("resume_doc_input", ""),
            key="resume_doc_input",
        )
        load_resume_clicked = st.button("Load resume from Google Docs", use_container_width=True)

        sheet_input = st.text_input(
            "Tracker Google Sheet URL or id (optional)",
            value=st.session_state.get("sheet_input", ""),
            key="sheet_input",
        )
        use_sheet_clicked = st.button("Use this tracker sheet", use_container_width=True)
        create_sheet_clicked = st.button("Create a new tracker sheet", use_container_width=True)
        disconnect_clicked = st.button("Disconnect Google", use_container_width=True, disabled=not credentials)

        st.divider()
        st.header("Search Preferences")
        st.session_state["search_query"] = st.text_input(
            "Job title",
            value=st.session_state.get("search_query", config.default_query),
            key="search_query_input",
        )
        location_choice = _render_location_input(default_location=config.default_location)
        st.session_state["search_limit"] = st.slider(
            "Results to fetch",
            min_value=10,
            max_value=100,
            value=st.session_state.get("search_limit", config.default_limit),
            step=5,
        )
        run_search = st.button("Find matched jobs", use_container_width=True)

    if disconnect_clicked:
        _disconnect_google_session()
        st.rerun()

    if load_resume_clicked:
        if not credentials or not docs_repo:
            st.warning("Grant Google access before loading your resume.")
        else:
            try:
                document_id = extract_document_id(resume_doc_input)
                resume_text = docs_repo.fetch_document_text(document_id)
                if not resume_text.strip():
                    st.warning("The Google Doc is readable but currently empty.")
                else:
                    st.session_state["resume_text"] = resume_text
                    st.session_state["matched_rows"] = []
                    st.session_state["auto_search_done"] = False
                    st.success("Resume loaded from Google Docs.")
            except Exception as exc:
                logger.exception("Failed to load resume from Google Docs: %s", exc)
                st.error("Could not load resume from Google Docs. Check access and document URL.")

    if use_sheet_clicked:
        if not credentials or not sheets_repo:
            st.warning("Grant Google access before connecting a tracker sheet.")
        else:
            try:
                spreadsheet_id = extract_spreadsheet_id(sheet_input)
                sheets_repo.use_spreadsheet(spreadsheet_id)
                st.session_state["tracker_sheet_id"] = spreadsheet_id
                st.success("Tracker sheet connected.")
            except Exception as exc:
                logger.exception("Failed to use provided tracker sheet: %s", exc)
                st.error("Could not access the provided Google Sheet.")

    if create_sheet_clicked:
        if not credentials or not sheets_repo:
            st.warning("Grant Google access before creating a tracker sheet.")
        else:
            try:
                spreadsheet_id = sheets_repo.create_tracker_spreadsheet()
                st.session_state["tracker_sheet_id"] = spreadsheet_id
                st.success("Created a new tracker sheet in your Google account.")
            except Exception as exc:
                logger.exception("Failed to create tracker sheet: %s", exc)
                st.error("Could not create a new tracker sheet with current permissions.")

    active_sheet_id = st.session_state.get("tracker_sheet_id")
    if active_sheet_id and sheets_repo:
        sheets_repo.use_spreadsheet(active_sheet_id)
        st.info(f"Active tracker sheet: {sheets_repo.spreadsheet_url()}")

    resume_text = st.session_state.get("resume_text", "")
    if resume_text:
        st.success("Resume is loaded and ready for matching.")
    else:
        st.warning("Load your resume from Google Docs to start matching jobs.")

    query = st.session_state.get("search_query", config.default_query)
    limit = st.session_state.get("search_limit", config.default_limit)
    if run_search:
        if not credentials:
            st.warning("Grant Google access to view matched jobs.")
        elif not resume_text.strip():
            st.warning("Please load your resume from Google Docs before searching.")
        else:
            _search_and_store_matches(
                scraper=scraper,
                matcher=matcher,
                query=query,
                location=location_choice,
                limit=limit,
                resume_text=resume_text,
            )
            st.session_state["auto_search_done"] = True

    if (
        credentials
        and resume_text.strip()
        and not st.session_state.get("matched_rows")
        and not st.session_state.get("auto_search_done")
    ):
        _search_and_store_matches(
            scraper=scraper,
            matcher=matcher,
            query=query,
            location=location_choice,
            limit=limit,
            resume_text=resume_text,
        )
        st.session_state["auto_search_done"] = True

    _render_matched_jobs_section(
        sheets_repo=sheets_repo,
        is_connected=bool(credentials),
        auth_url=auth_url,
    )
    _render_tracker_section(
        sheets_repo=sheets_repo,
        is_connected=bool(credentials),
        auth_url=auth_url,
    )


def _apply_minimal_streamlit_chrome() -> None:
    st.markdown(
        """
        <style>
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}
        [data-testid="stToolbar"] {display: none !important;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _initialize_state(default_query: str, default_location: str, default_limit: int) -> None:
    st.session_state.setdefault("google_oauth_state", "")
    st.session_state.setdefault("google_token_info", None)
    st.session_state.setdefault("resume_text", "")
    st.session_state.setdefault("resume_doc_input", "")
    st.session_state.setdefault("sheet_input", "")
    st.session_state.setdefault("search_query", default_query)
    st.session_state.setdefault("search_limit", default_limit)
    st.session_state.setdefault("location_choice", default_location)
    st.session_state.setdefault("location_custom", default_location)
    st.session_state.setdefault("remote_filter", REMOTE_FILTER_OPTIONS[0])
    st.session_state.setdefault("location_sort", LOCATION_SORT_OPTIONS[0])
    st.session_state.setdefault("result_page", 1)
    st.session_state.setdefault("matched_rows", [])
    st.session_state.setdefault("tracker_sheet_id", "")
    st.session_state.setdefault("auto_search_done", False)


def _build_google_connect_link(oauth_config: GoogleOAuthConfig) -> str:
    auth_url, state = build_authorization_url(oauth_config)
    st.session_state["google_oauth_state"] = state
    return auth_url


def _handle_oauth_callback(oauth_config: GoogleOAuthConfig) -> None:
    code = st.query_params.get("code")
    if not code:
        return

    actual_state = st.query_params.get("state", "")
    expected_state = st.session_state.get("google_oauth_state", "")
    try:
        token_info = exchange_code_for_token_info(
            config=oauth_config,
            code=code,
            expected_state=expected_state,
            actual_state=actual_state,
        )
        st.session_state["google_token_info"] = token_info
        st.success("Google account connected successfully.")
    except Exception as exc:
        logger.exception("OAuth callback handling failed: %s", exc)
        st.error("Google sign-in failed. Please retry authorization.")
    finally:
        st.query_params.clear()


def _disconnect_google_session() -> None:
    st.session_state["google_token_info"] = None
    st.session_state["google_oauth_state"] = ""
    st.session_state["resume_text"] = ""
    st.session_state["tracker_sheet_id"] = ""
    st.session_state["matched_rows"] = []
    st.session_state["result_page"] = 1
    st.session_state["auto_search_done"] = False


def _render_location_input(default_location: str) -> str:
    default_choice = default_location if default_location in LOCATION_OPTIONS else "Custom"
    selected = st.selectbox(
        "Location preference",
        options=LOCATION_OPTIONS,
        index=LOCATION_OPTIONS.index(default_choice),
        key="location_select",
    )
    if selected == "Custom":
        custom = st.text_input(
            "Custom location",
            value=st.session_state.get("location_custom", default_location),
            key="location_custom",
        )
        st.session_state["location_choice"] = custom
        return custom

    st.session_state["location_choice"] = selected
    return selected


def _search_and_store_matches(
    scraper: ScrapingEngine,
    matcher: MatchingService,
    query: str,
    location: str,
    limit: int,
    resume_text: str,
) -> None:
    with st.spinner("Searching jobs and calculating match scores..."):
        jobs = scraper.search_jobs(query=query, location=location, limit=limit)

    if not jobs:
        st.warning("No jobs found. Try a different title, location, or broader search settings.")
        st.session_state["matched_rows"] = []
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

    rows.sort(key=lambda item: item["match_pct"], reverse=True)
    st.session_state["matched_rows"] = rows
    st.session_state["result_page"] = 1


def _render_matched_jobs_section(
    sheets_repo: SheetsRepository | None,
    is_connected: bool,
    auth_url: str,
) -> None:
    st.subheader("Matched Job Listings")
    if not is_connected:
        empty_df = pd.DataFrame(
            columns=["title", "company", "location", "source", "match_pct", "missing_keywords", "link"]
        )
        st.dataframe(empty_df, use_container_width=True, hide_index=True)
        st.info("Grant Google access to load resume content and view matched jobs.")
        st.link_button("Grant Google Docs + Sheets access", auth_url, use_container_width=True)
        return

    matched_rows = st.session_state.get("matched_rows", [])
    if not matched_rows:
        st.info("Run a search to view your matched job listings.")
        return

    df = pd.DataFrame(matched_rows)
    col1, col2 = st.columns(2)
    with col1:
        remote_filter = st.selectbox(
            "Remote filter",
            options=REMOTE_FILTER_OPTIONS,
            index=REMOTE_FILTER_OPTIONS.index(st.session_state.get("remote_filter", REMOTE_FILTER_OPTIONS[0])),
        )
    with col2:
        location_sort = st.selectbox(
            "Location sort",
            options=LOCATION_SORT_OPTIONS,
            index=LOCATION_SORT_OPTIONS.index(st.session_state.get("location_sort", LOCATION_SORT_OPTIONS[0])),
        )

    st.session_state["remote_filter"] = remote_filter
    st.session_state["location_sort"] = location_sort
    filtered_df = _apply_result_filters(df, remote_filter=remote_filter, location_sort=location_sort)

    if filtered_df.empty:
        st.warning("No jobs match the current remote/location filters.")
        return

    total_pages = max(1, math.ceil(len(filtered_df) / PAGE_SIZE))
    current_page = min(max(st.session_state.get("result_page", 1), 1), total_pages)

    nav_prev, nav_next, nav_page = st.columns([1, 1, 2])
    if nav_prev.button("Previous", disabled=current_page <= 1):
        current_page -= 1
    if nav_next.button("Next", disabled=current_page >= total_pages):
        current_page += 1
    current_page = int(
        nav_page.number_input("Page", min_value=1, max_value=total_pages, value=current_page, step=1)
    )
    st.session_state["result_page"] = current_page

    start = (current_page - 1) * PAGE_SIZE
    end = start + PAGE_SIZE
    page_df = filtered_df.iloc[start:end].reset_index(drop=True)

    st.caption(f"Showing page {current_page} of {total_pages} ({len(filtered_df)} total matched jobs)")
    st.dataframe(page_df, use_container_width=True, hide_index=True)

    selection_options = list(range(len(page_df)))
    selected_row = st.selectbox(
        "Select a job from this page to add to tracker",
        options=selection_options,
        format_func=lambda idx: f"{idx + 1}. {page_df.iloc[idx]['title']} @ {page_df.iloc[idx]['company']}",
    )

    method_col, notes_col = st.columns([1, 2])
    with method_col:
        method = st.selectbox("Application method", ["Direct", "Referral"])
    with notes_col:
        notes = st.text_input("Notes", value="")

    if st.button("Add selected job to tracker", use_container_width=True):
        if not sheets_repo:
            st.warning("Grant Google access before adding jobs to tracker.")
            return
        sheet_id = st.session_state.get("tracker_sheet_id", "")
        if not sheet_id:
            st.warning("Connect an existing tracker sheet or create a new one first.")
            return

        sheets_repo.use_spreadsheet(sheet_id)
        selected = page_df.iloc[int(selected_row)]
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
        inserted = sheets_repo.append_record(record)
        if inserted:
            st.success("Added job to tracker sheet.")
        else:
            st.error("Could not add this job to your tracker sheet.")


def _render_tracker_section(
    sheets_repo: SheetsRepository | None,
    is_connected: bool,
    auth_url: str,
) -> None:
    st.subheader("Application Tracker")
    if not is_connected:
        empty_df = pd.DataFrame(columns=["date_added", "title", "company", "match_pct", "status", "method", "source"])
        st.dataframe(empty_df, use_container_width=True, hide_index=True)
        st.info("Grant Google access to connect or create your tracker sheet.")
        st.link_button("Grant Google Docs + Sheets access", auth_url, use_container_width=True)
        return

    sheet_id = st.session_state.get("tracker_sheet_id", "")
    if not sheet_id:
        st.info("Connect a Google Sheet to start tracking job applications.")
        return

    if not sheets_repo:
        st.info("Tracker unavailable until Google access is granted.")
        return

    sheets_repo.use_spreadsheet(sheet_id)
    records = sheets_repo.read_records()
    if not records:
        st.info("No tracker records available yet.")
        return

    tracker_df = pd.DataFrame(records)
    st.dataframe(tracker_df, use_container_width=True, hide_index=True)


def _apply_result_filters(df: pd.DataFrame, remote_filter: str, location_sort: str) -> pd.DataFrame:
    filtered_df = df.copy()
    location_series = filtered_df["location"].fillna("").astype(str)
    is_remote = location_series.str.contains("remote", case=False, na=False)

    if remote_filter == "Remote only":
        filtered_df = filtered_df[is_remote]
    elif remote_filter == "Exclude remote jobs":
        filtered_df = filtered_df[~is_remote]

    if location_sort == "Location A-Z":
        filtered_df = filtered_df.sort_values(by="location", ascending=True)
    elif location_sort == "Location Z-A":
        filtered_df = filtered_df.sort_values(by="location", ascending=False)
    else:
        filtered_df = filtered_df.sort_values(by="match_pct", ascending=False)

    return filtered_df.reset_index(drop=True)
