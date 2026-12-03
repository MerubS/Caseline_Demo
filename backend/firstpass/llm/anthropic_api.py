"""Anthropic Messages API behind the Converse format."""
from typing import Any

from .. import config

_client = None


def client():
    global _client
    if _client is None:
        from anthropic import Anthropic  # SDK retries rate limits, timeouts and 5xx with backoff

        _client = Anthropic(api_key=config.ANTHROPIC_API_KEY or None, timeout=config.LLM_TIMEOUT_S,
                            max_retries=config.LLM_MAX_RETRIES)
    return _client


def set_client(fake) -> None:
    global _client
    _client = fake


def _block(b: dict) -> dict:
    if "text" in b:
        return {"type": "text", "text": b["text"]}
    if "toolUse" in b:
        u = b["toolUse"]
        return {"type": "tool_use", "id": u["toolUseId"], "name": u["name"], "input": u["input"]}
    r = b["toolResult"]
    return {"type": "tool_result", "tool_use_id": r["toolUseId"], "is_error": r.get("status") == "error",
            "content": "".join(c.get("text", "") for c in r.get("content", []))}


def to_messages(messages: list[dict]) -> list[dict]:
    return [{"role": m["role"], "content": [_block(b) for b in m["content"]]} for m in messages]


def to_tools(tools: list[dict]) -> list[dict]:
    return [{"name": t["toolSpec"]["name"], "description": t["toolSpec"].get("description", ""),
             "input_schema": t["toolSpec"]["inputSchema"]["json"]} for t in tools]


def to_tool_choice(choice: dict | None) -> dict:
    if not choice or "auto" in choice:
        return {"type": "auto"}
    if "any" in choice:
        return {"type": "any"}
    return {"type": "tool", "name": choice["tool"]["name"]}


def from_response(data: dict):
    from ..bedrock import Reply

    content: list[dict] = []
    for b in data.get("content", []):
        if b.get("type") == "text":
            content.append({"text": b["text"]})
        elif b.get("type") == "tool_use":
            content.append({"toolUse": {"toolUseId": b["id"], "name": b["name"], "input": b["input"]}})
    usage = data.get("usage") or {}
    return Reply(text="".join(b.get("text", "") for b in content), tool_uses=[b["toolUse"] for b in content if "toolUse" in b],
                 stop_reason=data.get("stop_reason") or "",
                 # input_tokens excludes prompt-cache reads and writes; both are billed input.
                 input_tokens=sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens",
                                                              "cache_creation_input_tokens")),
                 output_tokens=usage.get("output_tokens") or 0, raw_content=content)


def converse(model_id: str, system: str, messages: list[dict], tools: list[dict] | None, max_tokens: int,
             tool_choice: dict | None):
    kwargs: dict[str, Any] = {"model": model_id, "system": system, "messages": to_messages(messages), "max_tokens": max_tokens}
    if tools:
        kwargs["tools"] = to_tools(tools)
        kwargs["tool_choice"] = to_tool_choice(tool_choice)
    res = client().messages.create(**kwargs)
    return from_response(res.model_dump() if hasattr(res, "model_dump") else res)
