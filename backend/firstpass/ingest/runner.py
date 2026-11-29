"""Where ingest runs. The demo runs in-process (ENG-2); a Step Functions runner can implement the same interface,
mapping stages 2 to 5 to Map states (one item per page for text and classification, one per document for
extraction) with the claim-wide link stage and the finish stage as single tasks after them."""
import logging
import threading
from typing import Protocol

from .pipeline import ingest_batch

log = logging.getLogger(__name__)


class IngestRunner(Protocol):
    def start(self, claim_id: str, batch_id: str, pdf_bytes: bytes) -> None: ...


class SyncRunner:
    """Runs inline (CLI and tests)."""

    def __init__(self, **options) -> None:
        self.options = options
        self.last_stats: dict | None = None

    def start(self, claim_id: str, batch_id: str, pdf_bytes: bytes) -> None:
        self.last_stats = ingest_batch(claim_id, batch_id, pdf_bytes, **self.options)


class LocalRunner:
    """Runs ingest in a background thread and returns at once; the API polls the batch for progress."""

    def __init__(self, **options) -> None:
        self.options = options
        self.threads: dict[str, threading.Thread] = {}

    def start(self, claim_id: str, batch_id: str, pdf_bytes: bytes) -> None:
        def work() -> None:
            try:
                ingest_batch(claim_id, batch_id, pdf_bytes, **self.options)
            except Exception as e:  # ingest_batch already marked the batch failed
                # Type only: messages from model output can contain page text (SEC-5).
                log.error("ingest failed for batch %s: %s", batch_id, type(e).__name__)

        t = threading.Thread(target=work, name=f"ingest-{batch_id}", daemon=True)
        self.threads[batch_id] = t
        t.start()
