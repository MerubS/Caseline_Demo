"""Settings from environment variables. Model choice is configuration, not code (MOD-1)."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

# Optional backend/.env (git-ignored). Real environment variables win over it.
load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)


def _num(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://firstpass:firstpass@localhost:5433/firstpass")

# Providers are configuration (decision 0007). LLM: bedrock | openai (any OpenAI-compatible server, e.g. Ollama)
# | anthropic. Embeddings: bedrock | openai. Calls keep the Converse message format whatever the provider.
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "bedrock").lower()
EMBED_PROVIDER = os.environ.get("EMBED_PROVIDER", "bedrock").lower()
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "")  # blank = OpenAI's API; Ollama = http://localhost:11434/v1
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")  # any non-empty string for Ollama
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
EMBED_BASE_URL = os.environ.get("EMBED_BASE_URL", "") or OPENAI_BASE_URL
EMBED_API_KEY = os.environ.get("EMBED_API_KEY", "") or OPENAI_API_KEY
EMBED_SEND_DIMENSIONS = os.environ.get("EMBED_SEND_DIMENSIONS", "false").lower() in ("1", "true", "yes")
LLM_TIMEOUT_S = _num("LLM_TIMEOUT_S", 120)  # local models are slow
LLM_MAX_RETRIES = int(_num("LLM_MAX_RETRIES", 4))  # rate limits, timeouts and 5xx, with backoff
_LOCAL_MODELS = any(h in OPENAI_BASE_URL for h in ("localhost", "127.0.0.1"))

# Model ids (Bedrock model ids by default; set provider model names when LLM_PROVIDER is not bedrock).
# Small model: page classification (runs on every page). Frontier model: extraction and agent reasoning.
SMALL_MODEL_ID = os.environ.get("SMALL_MODEL_ID", "us.openai.gpt-5.6-terra")
FRONTIER_MODEL_ID = os.environ.get("FRONTIER_MODEL_ID", "us.openai.gpt-5.6-sol")
CLASSIFY_MODEL_ID = os.environ.get("CLASSIFY_MODEL_ID", SMALL_MODEL_ID)
EXTRACT_MODEL_ID = os.environ.get("EXTRACT_MODEL_ID", FRONTIER_MODEL_ID)

# Dollars per 1,000 (input, output) tokens, by model id, for any provider. A model without a price (e.g. a local
# model) costs 0 and logs a warning once. Override with MODEL_PRICES='{"id": [in, out]}'.
MODEL_PRICES: dict[str, tuple[float, float]] = {
    SMALL_MODEL_ID: (0.0, 0.0),
    FRONTIER_MODEL_ID: (0.0, 0.0),
    **{k: tuple(v) for k, v in json.loads(os.environ.get("MODEL_PRICES", "{}")).items()},
}
EMBED_MODEL_ID = os.environ.get("EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
EMBED_DIMENSIONS = int(_num("EMBED_DIMENSIONS", 1024))

# Citation verification (CIT-2): fuzzy score out of 100 needed to accept a quote, and the
# shortest quote (normalized characters) allowed to match fuzzily. Shorter quotes must match exactly.
CITATION_MATCH_THRESHOLD = _num("CITATION_MATCH_THRESHOLD", 90)
CITATION_MIN_FUZZY_CHARS = int(_num("CITATION_MIN_FUZZY_CHARS", 20))

# Ingest
SCANNED_PAGE_MIN_CHARS = int(_num("SCANNED_PAGE_MIN_CHARS", 40))  # fewer extracted chars -> send to OCR
MAX_PDF_PAGES = int(_num("MAX_PDF_PAGES", 100))  # demo cap; the Step Functions path lifts it

# OCR for image-only pages (ING-4). Provider: textract | tesseract | fake | none. Textract runs in AWS_REGION.
OCR_PROVIDER = os.environ.get("OCR_PROVIDER", "textract")
OCR_DPI = int(_num("OCR_DPI", 200))
OCR_MAX_WORKERS = int(_num("OCR_MAX_WORKERS", 4))
TESSERACT_CMD = os.environ.get("TESSERACT_CMD", "")  # e.g. C:\Program Files\Tesseract-OCR\tesseract.exe
# Results keyed by the SHA-256 of the page image, so repeat runs make no calls. Local only; holds page text.
OCR_CACHE_DIR = os.environ.get("OCR_CACHE_DIR", str(Path(__file__).resolve().parents[1] / ".cache" / "ocr"))
CHUNK_SIZE = int(_num("CHUNK_SIZE", 500))
CHUNK_OVERLAP = int(_num("CHUNK_OVERLAP", 150))
# A local model server handles few requests at once, so fewer workers by default there.
CLASSIFY_WORKERS = int(_num("CLASSIFY_WORKERS", 2 if _LOCAL_MODELS else 6))
EXTRACT_WORKERS = int(_num("EXTRACT_WORKERS", 1 if _LOCAL_MODELS else 4))
EMBED_WORKERS = int(_num("EMBED_WORKERS", 2 if _LOCAL_MODELS else 4))
# Near-duplicate pages (ING-6): fuzz.ratio on normalized text at least this, lengths within this fraction of each
# other, and the same dates in the same order (see ingest/dedupe.py for why).
NEAR_DUP_MIN_SCORE = _num("NEAR_DUP_MIN_SCORE", 88)
NEAR_DUP_DATED_MIN_SCORE = _num("NEAR_DUP_DATED_MIN_SCORE", 80)  # when two or more dates on both pages all agree
NEAR_DUP_MAX_LEN_DIFF = _num("NEAR_DUP_MAX_LEN_DIFF", 0.15)

# Agent limits (AGT-6)
AGENT_MODEL_ID = os.environ.get("AGENT_MODEL_ID", FRONTIER_MODEL_ID)
AGENT_MAX_STEPS = int(_num("AGENT_MAX_STEPS", 25))
AGENT_MAX_TOKENS = int(_num("AGENT_MAX_TOKENS", 200_000))
AGENT_TIMEOUT_S = _num("AGENT_TIMEOUT_S", 240)

# API. POST /claims/{id}/runs starts the rule checks (`rules`) or, once it exists, the agent (`agent`).
RUN_MODE = os.environ.get("RUN_MODE", "rules")
# When set, every POST route needs the header X-Access-Code with this value (a demo gate, not real authentication).
ACCESS_CODE = os.environ.get("ACCESS_CODE", "")

# Deterministic rule checks (AGT-9): a treatment gap is longer than this many days; UR must decide a request within this.
TREATMENT_GAP_DAYS = int(_num("TREATMENT_GAP_DAYS", 60))
UR_WINDOW_DAYS = int(_num("UR_WINDOW_DAYS", 30))

