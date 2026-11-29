"""Settings from environment variables. Model choice is configuration, not code (MOD-1)."""
import os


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
EMBED_MODEL_ID = os.environ.get("EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
EMBED_DIMENSIONS = int(_num("EMBED_DIMENSIONS", 1024))

# Citation verification (CIT-2): fuzzy score out of 100 needed to accept a quote, and the
# shortest quote (normalized characters) allowed to match fuzzily. Shorter quotes must match exactly.
CITATION_MATCH_THRESHOLD = _num("CITATION_MATCH_THRESHOLD", 90)
CITATION_MIN_FUZZY_CHARS = int(_num("CITATION_MIN_FUZZY_CHARS", 20))

# Ingest
SCANNED_PAGE_MIN_CHARS = int(_num("SCANNED_PAGE_MIN_CHARS", 40))  # fewer extracted chars -> send to OCR
MAX_PDF_PAGES = int(_num("MAX_PDF_PAGES", 100))  # demo cap; the Step Functions path lifts it
CHUNK_SIZE = int(_num("CHUNK_SIZE", 500))
CHUNK_OVERLAP = int(_num("CHUNK_OVERLAP", 150))

# Agent limits (AGT-6)
AGENT_MAX_STEPS = int(_num("AGENT_MAX_STEPS", 25))
AGENT_MAX_TOKENS = int(_num("AGENT_MAX_TOKENS", 200_000))
AGENT_TIMEOUT_S = _num("AGENT_TIMEOUT_S", 240)
