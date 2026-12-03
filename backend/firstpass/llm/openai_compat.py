"""OpenAI-compatible Chat Completions (OpenAI's API, Ollama, vLLM, ...) behind the Converse format."""
import json
from typing import Any

from .. import config

_client = None
FINISH = {"tool_calls": "tool_use", "function_call": "tool_use", "stop": "end_turn", "length": "max_tokens"}


def client():
    global _client
    if _client is None:
        from openai import OpenAI  # SDK retries rate limits, timeouts and 5xx with backoff

        _client = OpenAI(base_url=config.OPENAI_BASE_URL or None, api_key=config.OPENAI_API_KEY or None,
                         timeout=config.LLM_TIMEOUT_S, max_retries=config.LLM_MAX_RETRIES)
    return _client


def set_client(fake) -> None:
    global _client
    _client = fake


def _text(blocks: list[dict]) -> str:
    return "".join(b.get("text", "") for b in blocks)


def to_messages(system: str, messages: list[dict]) -> list[dict]:
    """Converse messages -> Chat Completions messages."""
    out: list[dict] = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m["content"]
        if m["role"] == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": _text(blocks) or None}
            calls = [b["toolUse"] for b in blocks if "toolUse" in b]
            if calls:
                msg["tool_calls"] = [{"id": c["toolUseId"], "type": "function", "function": {
                    "name": c["name"],
                    # Invalid JSON from the model comes back as a raw string; send it back as it was.
                    "arguments": c["input"] if isinstance(c["input"], str) else json.dumps(c["input"])}} for c in calls]
            out.append(msg)
            continue
        for b in blocks:  # tool results first: they answer the previous assistant turn
            if "toolResult" in b:
                r = b["toolResult"]
                out.append({"role": "tool", "tool_call_id": r["toolUseId"], "content": _text(r.get("content", []))})
        if text := _text(blocks):
            out.append({"role": "user", "content": text})
    return out


def to_tools(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["toolSpec"]["name"], "description": t["toolSpec"].get("description", ""),
                                              "parameters": t["toolSpec"]["inputSchema"]["json"]}} for t in tools]


def to_tool_choice(choice: dict | None) -> Any:
    if not choice or "auto" in choice:
        return "auto"
    if "any" in choice:
        return "required"
    return {"type": "function", "function": {"name": choice["tool"]["name"]}}


def from_response(data: dict):
    """Chat Completions response (dict) -> Reply."""
    from ..bedrock import Reply

    choice = data["choices"][0]
    msg = choice["message"]
    content: list[dict] = []
    if msg.get("content"):
        content.append({"text": msg["content"]})
    for call in msg.get("tool_calls") or []:
        raw = call["function"].get("arguments") or "{}"
        try:
            args: Any = json.loads(raw)
        except json.JSONDecodeError:
            args = raw  # structured() fails validation on it and asks again with the error
        content.append({"toolUse": {"toolUseId": call["id"], "name": call["function"]["name"], "input": args}})
    usage = data.get("usage") or {}
    return Reply(text=_text(content), tool_uses=[b["toolUse"] for b in content if "toolUse" in b],
                 stop_reason=FINISH.get(choice.get("finish_reason") or "", choice.get("finish_reason") or ""),
                 input_tokens=usage.get("prompt_tokens") or 0, output_tokens=usage.get("completion_tokens") or 0,
                 raw_content=content)


def converse(model_id: str, system: str, messages: list[dict], tools: list[dict] | None, max_tokens: int,
             tool_choice: dict | None):
    kwargs: dict[str, Any] = {"model": model_id, "messages": to_messages(system, messages)}
    # OpenAI's own API wants max_completion_tokens (newer models reject max_tokens); compatible servers take max_tokens.
    kwargs["max_tokens" if config.OPENAI_BASE_URL else "max_completion_tokens"] = max_tokens
    if tools:
        kwargs["tools"] = to_tools(tools)
        kwargs["tool_choice"] = to_tool_choice(tool_choice)
    res = client().chat.completions.create(**kwargs)
    return from_response(res.model_dump() if hasattr(res, "model_dump") else res)
