"""Where a review run executes, like ingest's runners: inline for the CLI and tests, a thread for the API."""
import logging
import threading

from .loop import run_review

log = logging.getLogger(__name__)


class SyncRunner:
    """Runs inline (CLI and tests)."""

    def start(self, claim_id: str, batch_id: str | None, run_id: str) -> None:
        run_review(claim_id, batch_id, run_id)


class LocalRunner:
    """Runs in a background thread and returns at once; the API polls the run and its steps."""

    def __init__(self) -> None:
        self.threads: dict[str, threading.Thread] = {}

    def start(self, claim_id: str, batch_id: str | None, run_id: str) -> threading.Thread:
        def work() -> None:
            try:
                run_review(claim_id, batch_id, run_id)
            except Exception as e:  # type only: messages can quote stored text (SEC-5)
                log.error("review run %s failed: %s", run_id, type(e).__name__)

        t = threading.Thread(target=work, name=f"review-{run_id}", daemon=True)
        self.threads[run_id] = t
        t.start()
        return t
