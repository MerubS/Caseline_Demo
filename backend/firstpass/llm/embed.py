"""Text embeddings (RET-1) on config.EMBED_PROVIDER: Bedrock Titan v2, or an OpenAI-compatible /embeddings endpoint."""
import json

from .. import config

BATCH = 64
_client = None


def client():
    global _client
    if _client is None:
        from openai import OpenAI

        _client = OpenAI(base_url=config.EMBED_BASE_URL or None, api_key=config.EMBED_API_KEY or None,
                         timeout=config.LLM_TIMEOUT_S, max_retries=config.LLM_MAX_RETRIES)
    return _client


def set_client(fake) -> None:
    global _client
    _client = fake


def _check(vectors: list[list[float]]) -> list[list[float]]:
    for v in vectors:
        if len(v) != config.EMBED_DIMENSIONS:
            raise ValueError(f"embedding model {config.EMBED_MODEL_ID} returned {len(v)} values; the schema stores "
                             f"{config.EMBED_DIMENSIONS} (EMBED_DIMENSIONS). Use a {config.EMBED_DIMENSIONS}-dimension model.")
    return vectors


def embed_with_usage(texts: list[str]) -> tuple[list[list[float]], int]:
    """(one vector per text, input tokens)."""
    if config.EMBED_PROVIDER == "bedrock":
        from ..bedrock import client as bedrock_client

        vectors, tokens = [], 0
        for t in texts:  # Titan takes one text per call
            body = json.dumps({"inputText": t, "dimensions": config.EMBED_DIMENSIONS, "normalize": True})
            res = bedrock_client().invoke_model(modelId=config.EMBED_MODEL_ID, body=body, contentType="application/json",
                                                accept="application/json")
            data = json.loads(res["body"].read())
            vectors.append(data["embedding"])
            tokens += int(data.get("inputTextTokenCount", 0))
        return _check(vectors), tokens
    if config.EMBED_PROVIDER != "openai":
        raise ValueError(f"unknown EMBED_PROVIDER {config.EMBED_PROVIDER!r} (bedrock | openai)")
    vectors, tokens = [], 0
    extra = {"dimensions": config.EMBED_DIMENSIONS} if config.EMBED_SEND_DIMENSIONS else {}
    for i in range(0, len(texts), BATCH):
        res = client().embeddings.create(model=config.EMBED_MODEL_ID, input=texts[i:i + BATCH], **extra)
        data = res.model_dump() if hasattr(res, "model_dump") else res
        vectors += [d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])]
        tokens += (data.get("usage") or {}).get("prompt_tokens") or 0
    return _check(vectors), tokens


def embed(texts: list[str]) -> list[list[float]]:
    return embed_with_usage(texts)[0]
