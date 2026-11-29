"""Bedrock client and a thin Converse wrapper (ported from PaperChat's agent).

Converse works the same across model families, so swapping models is a config change.
No temperature/top_p: newer models reject sampling parameters.
"""
from dataclasses import dataclass, field
from typing import Any

import boto3
from botocore.config import Config

from . import config

_client = None


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-runtime", region_name=config.AWS_REGION,
            config=Config(max_pool_connections=16, retries={"max_attempts": 6, "mode": "adaptive"}),
        )
    return _client


def set_client(fake) -> None:
    """Tests swap in a fake client so no paid calls run in CI (MOD-4)."""
    global _client
    _client = fake


@dataclass
class Reply:
    text: str
    tool_uses: list[dict] = field(default_factory=list)
    stop_reason: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    raw_content: list[dict] = field(default_factory=list)


def converse(model_id: str, system: str, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = 2048) -> Reply:
    kwargs: dict[str, Any] = dict(modelId=model_id, system=[{"text": system}], messages=messages,
                                  inferenceConfig={"maxTokens": max_tokens})
    if tools:
        kwargs["toolConfig"] = {"tools": tools, "toolChoice": {"auto": {}}}
    res = client().converse(**kwargs)
    content = res["output"]["message"]["content"]
    usage = res.get("usage", {})
    return Reply(
        text="".join(b.get("text", "") for b in content),
        tool_uses=[b["toolUse"] for b in content if "toolUse" in b],
        stop_reason=res.get("stopReason", ""),
        input_tokens=usage.get("inputTokens", 0),
        output_tokens=usage.get("outputTokens", 0),
        raw_content=content,
    )
