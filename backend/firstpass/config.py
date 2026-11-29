"""Settings from environment variables. Model choice is configuration, not code (MOD-1)."""
import json
import os
from pathlib import Path


def _num(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://firstpass:firstpass@localhost:5433/firstpass")

# Models, called through the Bedrock Converse API.
# Small model: page classification (runs on every page). Frontier model: extraction and agent reasoning.
SMALL_MODEL_ID = os.environ.get("SMALL_MODEL_ID", "us.openai.gpt-5.6-terra")
FRONTIER_MODEL_ID = os.environ.get("FRONTIER_MODEL_ID", "us.openai.gpt-5.6-sol")
CLASSIFY_MODEL_ID = os.environ.get("CLASSIFY_MODEL_ID", SMALL_MODEL_ID)
EXTRACT_MODEL_ID = os.environ.get("EXTRACT_MODEL_ID", FRONTIER_MODEL_ID)

# Dollars per 1,000 (input, output) tokens, by model id. Fill in from the Bedrock price list; a model
# without a price costs 0 and logs a warning once. Override with MODEL_PRICES='{"id": [in, out]}'.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    SMALL_MODEL_ID: (0.0, 0.0),
    FRONTIER_MODEL_ID: (0.0, 0.0),
    **{k: tuple(v) for k, v in json.loads(os.environ.get("MODEL_PRICES", "{}")).items()},
}
EMBED_MODEL_ID =os.environ.get("EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
EMBED_DIMENSIONS = int(_num("EMBED_DIMENSIONS", 1024))

# Citation verification (CIT-2): fuzzy score out of 100 needed to accept a quote, and the
# shortest quote (normalized characters) allowed to match fuzzily. Shorter quotes must match exactly.
CITATION_MATCH_THRESHOLD = _num("CITATION_MATCH_THRESHOLD", 90)
CITATION_MIN_FUZZY_CHARS = int(_num("CITATION_MIN_FUZZY_CHARS", 20))

# Ingest
SCANNED_PAGE_MIN_CHARS = int(_num("SCANNED_PAGE_MIN_CHARS", 40))  # fewer extracted chars -> send to OCR
MAX_PDF_PAGES = int(_num("MAX_PDF_PAGES", 100))  # demo cap; the Step Functions path lifts it

# OCR for image-only pages (ING-4). Provider: textract | fake | none. Textract runs in AWS_REGION.
OCR_PROVIDER = os.environ.get("OCR_PROVIDER", "textract")
OCR_DPI = int(_num("OCR_DPI", 200))
OCR_MAX_WORKERS = int(_num("OCR_MAX_WORKERS", 4))
# Results keyed by the SHA-256 of the page image, so repeat runs make no calls. Local only; holds page text.
OCR_CACHE_DIR = os.environ.get("OCR_CACHE_DIR", str(Path(__file__).resolve().parents[1] / ".cache" / "ocr"))
CHUNK_SIZE = int(_num("CHUNK_SIZE", 500))
CHUNK_OVERLAP = int(_num("CHUNK_OVERLAP", 150))
CLASSIFY_WORKERS = int(_num("CLASSIFY_WORKERS", 6))
EXTRACT_WORKERS = int(_num("EXTRACT_WORKERS", 4))
EMBED_WORKERS = int(_num("EMBED_WORKERS", 4))
# Near-duplicate pages (ING-6): fuzz.ratio on normalized text at least this, lengths within this fraction of each
# other, and the same dates in the same order (see ingest/dedupe.py for why).
NEAR_DUP_MIN_SCORE = _num("NEAR_DUP_MIN_SCORE", 88)
NEAR_DUP_MAX_LEN_DIFF = _num("NEAR_DUP_MAX_LEN_DIFF", 0.15)

# Agent limits (AGT-6)
AGENT_MAX_STEPS = int(_num("AGENT_MAX_STEPS", 25))
AGENT_MAX_TOKENS = int(_num("AGENT_MAX_TOKENS", 200_000))
AGENT_TIMEOUT_S = _num("AGENT_TIMEOUT_S", 240)
