import logging
import math
from datetime import date, datetime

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
JOBS_DISPLAY_COLUMNS = {
    "title": "Job Title",
    "company": "Company",
    "location": "Location",
    "source": "Source",
    "match_pct": "Match Percentage",
    "missing_keywords": "Missing Keywords",
    "link": "Job Link",
}
TRACKER_DISPLAY_COLUMNS = {
    "date_added": "Date Added",
    "title": "Job Title",
    "company": "Company",
    "match_pct": "Match Percentage",
    "status": "Application Status",
    "method": "Application Method",
    "source": "Source",
    "link": "Job Link",
    "notes": "Notes",
}


def run_dashboard() -> None:
    st.set_page_config(page_title="CareerSprint", page_icon="🚀", layout="wide")
    _apply_minimal_streamlit_chrome()
    st.title("Career Sprint")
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

    if credentials:
        status_col, action_col = st.columns([5, 1])
        status_col.success("Google account connected")
        if action_col.button("Disconnect", use_container_width=True):
            _disconnect_google_session()
            st.rerun()
    elif oauth_error_message:
        st.warning(oauth_error_message)

    st.markdown(
        f"🔒 Google Docs access loads your resume, and Sheets access lets you track selected jobs. [Grant Access]({auth_url})."
    )
    _render_selected_file_controls(is_connected=bool(credentials))

    active_view = _resolve_active_view()
    _render_view_switcher(active_view)

    if active_view == "Jobs":
        if not credentials:
            _render_matched_jobs_section(
                sheets_repo=sheets_repo,
                is_connected=False,
            )
            return

        selected_doc_id = st.session_state.get("selected_resume_doc_id", "")
        selected_sheet_id = st.session_state.get("selected_tracker_sheet_id", "")
        if not selected_doc_id or not selected_sheet_id:
            st.warning("Select both a Resume Doc and Tracker Sheet above before continuing.")
            _render_matched_jobs_section(
                sheets_repo=sheets_repo,
                is_connected=False,
            )
            return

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

        load_col, search_col, refresh_col = st.columns(3)
        load_resume_clicked = load_col.button("Load resume from selected Doc", use_container_width=True)
        run_search = search_col.button("Find matched jobs", use_container_width=True)
        refresh_jobs = refresh_col.button("Refresh jobs", use_container_width=True)
        st.caption("Need the latest postings? Click **Refresh jobs** to re-run the search.")

        if load_resume_clicked:
            try:
                resume_text = docs_repo.fetch_document_text(selected_doc_id) if docs_repo else ""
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

        resume_text = st.session_state.get("resume_text", "")
        if resume_text:
            st.success("Resume is loaded and ready for matching.")
        else:
            st.info("Load your resume to start matching jobs.")

        query = st.session_state.get("search_query", config.default_query)
        limit = st.session_state.get("search_limit", config.default_limit)
        if run_search or refresh_jobs:
            if not resume_text.strip():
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
            resume_text.strip()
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

        st.caption(f"Last job fetch: {_format_last_run(st.session_state.get('last_job_fetch_at'))}")
        _render_matched_jobs_section(
            sheets_repo=sheets_repo,
            is_connected=True,
        )
        return

    if not credentials:
        _render_tracker_section(
            sheets_repo=sheets_repo,
            is_connected=False,
        )
        return

    selected_sheet_id = st.session_state.get("selected_tracker_sheet_id", "")
    if not selected_sheet_id:
        st.warning("Select a Tracker Sheet above before opening Tracker view.")
        _render_tracker_section(
            sheets_repo=sheets_repo,
            is_connected=False,
        )
        return

    st.session_state["tracker_sheet_id"] = selected_sheet_id
    active_sheet_id = selected_sheet_id
    if active_sheet_id and sheets_repo:
        sheets_repo.use_spreadsheet(active_sheet_id)
        st.info(f"Active tracker sheet: {sheets_repo.spreadsheet_url()}")

    _render_tracker_section(
        sheets_repo=sheets_repo,
        is_connected=True,
    )


def _apply_minimal_streamlit_chrome() -> None:
    st.markdown(
        """
        <style>
        .stApp {
            background: linear-gradient(180deg, #f4f7fc 0%, #ecf3ff 100%);
        }
        .block-container {
            padding-top: 1.2rem !important;
            padding-bottom: 1.2rem !important;
        }
        #MainMenu {visibility: hidden;}
        footer {visibility: hidden;}
        [data-testid="stToolbar"] {display: none !important;}
        div.stButton > button {
            background-color: #1e40af;
            color: white;
            border: 1px solid #1e3a8a;
            border-radius: 8px;
        }
        div.stButton > button:hover {
            background-color: #1e3a8a;
            color: white;
        }
        [data-testid="stMarkdownContainer"] a {
            color: #1d4ed8;
        }
        @media (max-width: 1024px) {
            .block-container {
                display: none !important;
            }
            .stApp::before {
                content: "Desktop view only. Please open this app on a desktop or laptop browser.";
                position: fixed;
                inset: 0;
                z-index: 9999;
                display: flex;
                align-items: center;
                justify-content: center;
                text-align: center;
                padding: 2rem;
                background: #f4f7fc;
                color: #0f172a;
                font-size: 1.1rem;
                font-weight: 600;
            }
        }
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
    st.session_state.setdefault("last_job_fetch_at", "")
    st.session_state.setdefault("selected_resume_doc_id", "")
    st.session_state.setdefault("selected_tracker_sheet_id", "")


def _resolve_active_view() -> str:
    view = str(st.query_params.get("view", "jobs")).strip().lower()
    if view not in {"jobs", "tracker"}:
        view = "jobs"
    return "Jobs" if view == "jobs" else "Tracker"


def _render_view_switcher(active_view: str) -> None:
    jobs_style = (
        "font-weight:800;font-size:1.25rem;color:#1d4ed8;"
        if active_view == "Jobs"
        else "font-weight:650;font-size:1.25rem;color:#1e3a8a;"
    )
    tracker_style = (
        "font-weight:800;font-size:1.25rem;color:#1d4ed8;"
        if active_view == "Tracker"
        else "font-weight:650;font-size:1.25rem;color:#1e3a8a;"
    )
    st.markdown(
        (
            f"<div style='margin-bottom:0.5rem'>"
            f"<a href='?view=jobs' style='text-decoration:none;{jobs_style}'>Jobs</a>"
            f" <span style='color:#475569;'>|</span> "
            f"<a href='?view=tracker' style='text-decoration:none;{tracker_style}'>Tracker</a>"
            f"</div>"
        ),
        unsafe_allow_html=True,
    )


def _format_last_run(last_run: str) -> str:
    if not last_run:
        return "Never"
    return last_run


def _render_selected_file_controls(is_connected: bool) -> None:
    label_doc, label_sheet, label_action = st.columns([2.2, 2.2, 1.2])
    label_doc.caption("Resume Google Doc URL or id")
    label_sheet.caption("Tracker Google Sheet URL or id")
    label_action.caption(" ")

    col_doc, col_sheet, col_action = st.columns([2.2, 2.2, 1.2])
    doc_input = col_doc.text_input(
        "Resume Google Doc URL or id",
        value=st.session_state.get("resume_doc_input", ""),
        key="resume_doc_input",
        label_visibility="collapsed",
    )
    sheet_input = col_sheet.text_input(
        "Tracker Google Sheet URL or id",
        value=st.session_state.get("sheet_input", ""),
        key="sheet_input",
        label_visibility="collapsed",
    )
    save_label = "Save selected files" if is_connected else "Set files for access"
    save_clicked = col_action.button(save_label, use_container_width=True)

    if save_clicked:
        try:
            selected_doc_id = extract_document_id(doc_input)
            selected_sheet_id = extract_spreadsheet_id(sheet_input)
            st.session_state["selected_resume_doc_id"] = selected_doc_id
            st.session_state["selected_tracker_sheet_id"] = selected_sheet_id
            st.session_state["tracker_sheet_id"] = selected_sheet_id
            st.success("Selected files saved. The app will use only these file IDs.")
        except Exception as exc:
            logger.exception("Failed to parse selected Google file references: %s", exc)
            st.error("Provide valid Google Doc and Sheet URLs (or IDs).")

    selected_doc_id = st.session_state.get("selected_resume_doc_id", "")
    selected_sheet_id = st.session_state.get("selected_tracker_sheet_id", "")
    if selected_doc_id and selected_sheet_id:
        st.caption(f"Using Resume Doc ID `{selected_doc_id}` and Tracker Sheet ID `{selected_sheet_id}`.")
    else:
        st.caption("Select one specific Resume Doc and one specific Tracker Sheet, then grant access.")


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
    st.session_state["last_job_fetch_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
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
) -> None:
    st.subheader("Jobs")
    if not is_connected:
        empty_df = pd.DataFrame(columns=list(JOBS_DISPLAY_COLUMNS.values()))
        st.dataframe(empty_df, use_container_width=True, hide_index=True)
        st.caption("Grant access above to load your resume and fetch matched jobs.")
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
    display_page_df = _format_jobs_df_for_display(page_df)

    st.caption(f"Showing page {current_page} of {total_pages} ({len(filtered_df)} total matched jobs)")
    st.dataframe(display_page_df, use_container_width=True, hide_index=True)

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
) -> None:
    st.subheader("Tracker")
    if not is_connected:
        empty_df = pd.DataFrame(columns=list(TRACKER_DISPLAY_COLUMNS.values()))
        st.dataframe(empty_df, use_container_width=True, hide_index=True)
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
    st.dataframe(_format_tracker_df_for_display(tracker_df), use_container_width=True, hide_index=True)


def _format_jobs_df_for_display(df: pd.DataFrame) -> pd.DataFrame:
    display_df = df.rename(columns=JOBS_DISPLAY_COLUMNS)
    ordered_columns = [name for name in JOBS_DISPLAY_COLUMNS.values() if name in display_df.columns]
    return display_df[ordered_columns]


def _format_tracker_df_for_display(df: pd.DataFrame) -> pd.DataFrame:
    display_df = df.rename(columns=TRACKER_DISPLAY_COLUMNS)
    ordered_columns = [name for name in TRACKER_DISPLAY_COLUMNS.values() if name in display_df.columns]
    return display_df[ordered_columns]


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
