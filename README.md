# Job Tracker

Connect your Google account, pull resume content from Google Docs, rank jobs by fit, and track applications in Google Sheets from one dashboard.

## Vision

`Job Tracker` helps job seekers run a focused pipeline:
- Collect opportunities from multiple sources
- Rank opportunities by resume relevance
- Persist and manage application states in Google Sheets

The project is intentionally designed for **local execution first** with clean, testable modules and practical observability.

## Tech Stack

- **Python 3.11+**
- **Streamlit** for the dashboard UI
- **Google OAuth + Docs + Sheets APIs** for user-consented resume access and tracker persistence
- **python-jobspy** for job scraping
- **Gemini API (optional)** for semantic match scoring
- **Logging module** for operational visibility

## Component Overview

```text
+--------------------+       +-----------------------+
| Streamlit UI       |-----> | Scraping Engine       |
| (job_tracker.ui)   |       | (job_tracker.scraping)|
+---------+----------+       +-----------+-----------+
          |                              |
          |                              v
          |                    +-----------------------+
          |                    | Matching Logic        |
          |                    | (job_tracker.matching)|
          |                    +-----------+-----------+
          |                                |
          v                                v
+--------------------+       +-----------------------+
| Dashboard Views    |<----->| Sheets Repository     |
| + Session State    |       | (job_tracker.storage) |
+--------------------+       +-----------------------+
```

## Repository Layout

```text
.
|-- app.py
|-- requirements.txt
|-- .env.example
|-- job_tracker/
|   |-- config.py
|   |-- logging_config.py
|   |-- models.py
|   |-- scraping/
|   |   `-- engine.py
|   |-- matching/
|   |   `-- scorer.py
|   |-- storage/
|   |   `-- sheets_repository.py
|   `-- ui/
|       `-- dashboard.py
`-- DESIGN.md
```

## Local Setup

1. Create and activate a virtual environment:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Prepare environment variables:

   ```bash
   cp .env.example .env
   ```

4. Add Google OAuth app credentials in `.env` (client id, client secret, redirect URI).

5. In the UI:
   - Authorize Google Docs + Sheets access
   - Load resume from a Google Doc URL
   - Connect or create a tracker Google Sheet
6. Run the app locally:

   ```bash
   streamlit run app.py
   ```

## Environment & Secrets

- Never commit `.env` or credential JSON files.
- Keep app-level secrets in env vars or deployment secret managers:
  - `GOOGLE_OAUTH_CLIENT_ID`
  - `GOOGLE_OAUTH_CLIENT_SECRET`
  - `GOOGLE_OAUTH_REDIRECT_URI`
  - `GOOGLE_SHEETS_WORKSHEET`
  - `GEMINI_API_KEY` (optional)
- End-user sheet and resume identifiers are collected through the UI after Google consent.

## Dependency Management

- Runtime dependencies are pinned in `requirements.txt`.
- Use `pip install -r requirements.txt` for deterministic setup.
- Prefer adding new dependencies explicitly and documenting intent in commit messages.

## Logging and Failure Strategy

- Uses Python `logging` with a single bootstrap function in `job_tracker.logging_config`.
- API and scraping operations are wrapped with guarded `try/except` blocks.
- UI reports user-facing warnings while logs capture technical diagnostics.

## Current Scope

- Local-only workflow
- No CI/CD and no containerization in this phase
- Focus on modular architecture, secure OAuth consent, and maintainable implementation
