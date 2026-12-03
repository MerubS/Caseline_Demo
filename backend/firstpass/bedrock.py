"""Bedrock client, a thin Converse wrapper (ported from PaperChat's agent), and structured output.

Converse works the same across model families, so swapping models is a config change (MOD-1).
No temperature/top_p: newer models reject sampling parameters.
"""
import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic import BaseModel, ValidationError

from . import config

log = logging.getLogger(__name__)

_client = None


def client():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-runtime", region_name=config.AWS_REGION,
            config=Config(max_pool_connections=16, retries={"max_attempts": 6, "mode": "adaptive"},
                          read_timeout=config.LLM_TIMEOUT_S),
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
             max_tokens: int = 2048, tool_choice: dict | None = None) -> Reply:
    """One model call in the Converse format, on config.LLM_PROVIDER (bedrock | openai | anthropic)."""
    if config.LLM_PROVIDER == "openai":
        from .llm import openai_compat
        return openai_compat.converse(model_id, system, messages, tools, max_tokens, tool_choice)
    if config.LLM_PROVIDER == "anthropic":
        from .llm import anthropic_api
        return anthropic_api.converse(model_id, system, messages, tools, max_tokens, tool_choice)
    if config.LLM_PROVIDER != "bedrock":
        raise ValueError(f"unknown LLM_PROVIDER {config.LLM_PROVIDER!r} (bedrock | openai | anthropic)")
    kwargs: dict[str, Any] = dict(modelId=model_id, system=[{"text": system}], messages=messages,
                                  inferenceConfig={"maxTokens": max_tokens})
    if tools:
        kwargs["toolConfig"] = {"tools": tools, "toolChoice": tool_choice or {"auto": {}}}
    res = client().converse(**kwargs)
    content = res["output"]["message"]["content"]
    usage = res.get("usage", {})
    return Reply(
        text="".join(b.get("text", "") for b in content),
        tool_uses=[b["toolUse"] for b in content if "toolUse" in b],
        stop_reason=res.get("stopReason", ""),
        # inputTokens excludes prompt-cache reads and writes; both are billed input, so they count.
        input_tokens=usage.get("inputTokens", 0) + usage.get("cacheReadInputTokens", 0) + usage.get("cacheWriteInputTokens", 0),
        output_tokens=usage.get("outputTokens", 0),
        raw_content=content,
    )


# ---------- usage and cost ----------

@dataclass
class Usage:
    model_id: str
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, r: Reply) -> None:
        self.input_tokens += r.input_tokens
        self.output_tokens += r.output_tokens


_warned_prices: set[str] = set()


def usage_cost(usage: Usage) -> float:
    """Dollars for a call, from config.MODEL_PRICES (per 1,000 input and output tokens)."""
    price = config.MODEL_PRICES.get(usage.model_id)
    if not price or not any(price):
        if usage.model_id not in _warned_prices:
            _warned_prices.add(usage.model_id)
            log.warning("no price set for model %s in MODEL_PRICES; cost is reported as 0", usage.model_id)
        return 0.0
    return round(usage.input_tokens / 1000 * price[0] + usage.output_tokens / 1000 * price[1], 6)


# ---------- structured output ----------

class ExtractionError(Exception):
    """The model's output did not validate after one retry (EXT-10). `raw` keeps it for debugging."""

    def __init__(self, message: str, raw: str, usage: Usage):
        super().__init__(message)
        self.raw = raw
        self.usage = usage


_no_forced_tool: set[str] = set()  # models that refused a forced tool choice; go straight to JSON
_no_forced_lock = threading.Lock()
_path_logged: set[str] = set()


def inline_refs(schema: dict) -> dict:
    """Replaces $ref/$defs with the definitions themselves; some model families reject references."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                target = walk(defs[node["$ref"].split("/")[-1]])
                return {**target, **{k: walk(v) for k, v in node.items() if k != "$ref"}}
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def first_json_object(text: str) -> Any:
    """The first JSON object in free text (models sometimes wrap it in prose or code fences)."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                return decoder.raw_decode(text, i)[0]
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON object in the reply")


def _refuses_forced_tool(e: Exception) -> bool:
    """True when the provider rejected a forced tool choice (Bedrock ValidationException, or an HTTP 400 that
    names tool_choice from an OpenAI-compatible server or Anthropic)."""
    if isinstance(e, ClientError):
        err = e.response.get("Error", {})
        return err.get("Code") == "ValidationException" and "toolchoice" in err.get("Message", "").lower()
    msg = str(e).lower().replace("_", "")
    return getattr(e, "status_code", None) in (400, 422) and "toolchoice" in msg


def _json_mode(model_id: str, why: str) -> None:
    with _no_forced_lock:
        _no_forced_tool.add(model_id)
    log.info("model %s %s; using JSON output from now on", model_id, why)


def structured[T: BaseModel](model_id: str, system: str, user_text: str, schema_model: type[T], tool_name: str,
               max_tokens: int = 4096) -> tuple[T, Usage]:
    """Asks for output matching `schema_model`, validates it, and retries once with the error (EXT-10).

    Forces a tool whose input schema is the model's JSON schema. If the model refuses a forced tool
    choice, asks for JSON only and parses the first object in the reply.
    """
    schema = inline_refs(schema_model.model_json_schema())
    tool = {"toolSpec": {"name": tool_name, "description": f"Record the {tool_name} result.", "inputSchema": {"json": schema}}}
    usage = Usage(model_id)
    messages: list[dict] = [{"role": "user", "content": [{"text": user_text}]}]
    forced = model_id not in _no_forced_tool
    json_system = (f"{system}\n\nReply with one JSON object only, no prose, matching this JSON schema:\n"
                   f"{json.dumps(schema, separators=(',', ':'))}")
    for attempt in (1, 2):
        reply = None
        if forced:
            try:
                reply = converse(model_id, system, messages, tools=[tool], max_tokens=max_tokens,
                                 tool_choice={"tool": {"name": tool_name}})
            except Exception as e:
                if not _refuses_forced_tool(e):
                    raise
                _json_mode(model_id, "refused a forced tool choice")
                forced = False
        if reply is None:
            reply = converse(model_id, json_system, messages, max_tokens=max_tokens)
        usage.add(reply)
        use = next((u for u in reply.tool_uses if u.get("name") == tool_name), None)
        if forced and use is None:  # ignored the forced tool: parse its text now, ask for JSON from here on
            _json_mode(model_id, "returned no tool call")
            forced = False
        if model_id not in _path_logged:
            _path_logged.add(model_id)
            log.info("structured output for %s: %s", model_id, "forced tool" if use else "JSON")
        raw_input = use["input"] if use else None
        raw = (raw_input if isinstance(raw_input, str) else json.dumps(raw_input, ensure_ascii=False)) if use else reply.text
        try:
            data = use["input"] if use else first_json_object(reply.text)
            return schema_model.model_validate(data), usage
        except (ValidationError, ValueError) as e:
            error = str(e)[:2000]
            if attempt == 2:
                raise ExtractionError(f"{tool_name}: output failed validation twice: {error[:300]}", raw, usage) from e
            # Send the error back and ask once more.
            messages.append({"role": "assistant", "content": reply.raw_content or [{"text": reply.text or "(empty)"}]})
            if use:
                messages.append({"role": "user", "content": [
                    {"toolResult": {"toolUseId": use["toolUseId"], "status": "error",
                                    "content": [{"text": f"Validation failed:\n{error}"}]}},
                    {"text": f"Call {tool_name} again with corrected input."}]})
            else:
                messages.append({"role": "user", "content": [
                    {"text": f"That did not validate:\n{error}\nReply with the corrected JSON object only."}]})
    raise AssertionError("unreachable")
