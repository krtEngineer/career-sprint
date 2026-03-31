from dotenv import load_dotenv

from job_tracker.logging_config import configure_logging
from job_tracker.ui.dashboard import run_dashboard


def main() -> None:
    # Allow refreshed local .env values to override stale process env values.
    load_dotenv(override=True)
    configure_logging()
    run_dashboard()


if __name__ == "__main__":
    main()
