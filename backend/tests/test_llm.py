"""Provider adapters (OpenAI-compatible, Anthropic), embeddings and Tesseract parsing. Fake clients, no network."""

import pytest
from pydantic import BaseModel

from firstpass import bedrock, config, ocr
from firstpass.llm import anthropic_api, embed, openai_compat
from firstpass.ocr import CachedOcr, FakeOcr, OcrLine, tesseract_lines


class Thing(BaseModel):
    name: str
    count: int


TOOL = {"toolSpec": {"name": "record_thing", "description": "d", "inputSchema": {"json": {"type": "object"}}}}
HISTORY = [
    {"role": "user", "content": [{"text": "hi"}]},
    {"role": "assistant", "content": [
        {"text": "calling"}, {"toolUse": {"toolUseId": "c1", "name": "record_thing", "input": {"name": "x"}}}]},
    {"role": "user", "content": [
        {"toolResult": {"toolUseId": "c1", "status": "error", "content": [{"text": "count missing"}]}},
        {"text": "try again"}]},
]


class Recorder:
    """Returns queued responses (dicts) or raises queued exceptions, recording every call's kwargs."""

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def create(self, **kw):
        self.calls.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeOpenAI:
    def __init__(self, *responses):
        self.rec = Recorder(*responses)
        self.chat = type("Chat", (), {"completions": self.rec})()


def oa_reply(content=None, calls=(), finish="stop", usage=(30, 7)):
    msg = {"role": "assistant", "content": content,
           "tool_calls": [{"id": f"call_{i}", "type": "function", "function": {"name": n, "arguments": a}}
                          for i, (n, a) in enumerate(calls)] or None}
    return {"choices": [{"message": msg, "finish_reason": finish}],
            "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}}


@pytest.fixture
def openai_provider(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "openai")
    yield
    openai_compat.set_client(None)
    bedrock._no_forced_tool.clear()


@pytest.fixture
def anthropic_provider(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "anthropic")
    yield
    anthropic_api.set_client(None)
    bedrock._no_forced_tool.clear()


# ---------- OpenAI-compatible ----------

def test_openai_translates_messages_tools_and_forced_choice(openai_provider):
    fake = FakeOpenAI(oa_reply(calls=[("record_thing", '{"name": "x", "count": 2}')], finish="tool_calls"))
    openai_compat.set_client(fake)
    r = bedrock.converse("m", "sys", HISTORY, tools=[TOOL], max_tokens=50, tool_choice={"tool": {"name": "record_thing"}})
    kw = fake.rec.calls[0]
    assert kw["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "calling", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "record_thing", "arguments": '{"name": "x"}'}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "count missing"},
        {"role": "user", "content": "try again"},
    ]
    assert kw["tools"] == [{"type": "function", "function": {"name": "record_thing", "description": "d", "parameters": {"type": "object"}}}]
    assert kw["tool_choice"] == {"type": "function", "function": {"name": "record_thing"}}
    assert kw["max_completion_tokens"] == 50 and "max_tokens" not in kw  # OpenAI's own API
    assert r.tool_uses == [{"toolUseId": "call_0", "name": "record_thing", "input": {"name": "x", "count": 2}}]
    assert (r.stop_reason, r.input_tokens, r.output_tokens) == ("tool_use", 30, 7)


@pytest.mark.parametrize("finish,expected", [("stop", "end_turn"), ("length", "max_tokens"), ("tool_calls", "tool_use")])
def test_openai_finish_reasons(openai_provider, finish, expected):
    openai_compat.set_client(FakeOpenAI(oa_reply("ok", finish=finish)))
    assert bedrock.converse("m", "s", [{"role": "user", "content": [{"text": "x"}]}]).stop_reason == expected


def test_openai_compatible_servers_get_max_tokens(openai_provider, monkeypatch):
    monkeypatch.setattr(config, "OPENAI_BASE_URL", "http://localhost:11434/v1")
    fake = FakeOpenAI(oa_reply("ok"))
    openai_compat.set_client(fake)
    bedrock.converse("llama", "s", [{"role": "user", "content": [{"text": "x"}]}], max_tokens=9)
    assert fake.rec.calls[0]["max_tokens"] == 9 and "tools" not in fake.rec.calls[0]


def test_openai_invalid_tool_json_goes_through_the_retry_loop(openai_provider):
    """Two-call tool loop: bad arguments, validation error sent back as a tool result, then valid arguments."""
    fake = FakeOpenAI(oa_reply(calls=[("record_thing", '{"name": "x", "count": ')], finish="tool_calls"),
                      oa_reply(calls=[("record_thing", '{"name": "x", "count": 3}')], finish="tool_calls"))
    openai_compat.set_client(fake)
    out, usage = bedrock.structured("gpt-x", "sys", "hi", Thing, "record_thing")
    assert out == Thing(name="x", count=3) and usage.input_tokens == 60
    second = fake.rec.calls[1]["messages"]
    assert second[2]["tool_calls"][0]["function"]["arguments"] == '{"name": "x", "count": '  # raw, as received
    assert second[3]["role"] == "tool" and second[3]["tool_call_id"] == "call_0"


def test_openai_no_tool_call_falls_back_to_json(openai_provider):
    fake = FakeOpenAI(oa_reply('Sure. {"name": "y", "count": 1}'), oa_reply('{"name": "z", "count": 2}'))
    openai_compat.set_client(fake)
    assert bedrock.structured("small-local", "sys", "hi", Thing, "record_thing")[0].name == "y"
    assert bedrock.structured("small-local", "sys", "again", Thing, "record_thing")[0].name == "z"
    assert "tools" not in fake.rec.calls[1] and "JSON schema" in fake.rec.calls[1]["messages"][0]["content"]


def test_openai_rejected_tool_choice_falls_back_to_json(openai_provider):
    class BadRequest(Exception):
        status_code = 400

    fake = FakeOpenAI(BadRequest("Error: 'tool_choice' is not supported for this model"), oa_reply('{"name": "a", "count": 4}'))
    openai_compat.set_client(fake)
    assert bedrock.structured("no-tools", "sys", "hi", Thing, "record_thing")[0].count == 4
    assert "no-tools" in bedrock._no_forced_tool


def test_openai_other_errors_are_raised(openai_provider):
    class ServerError(Exception):
        status_code = 500

    openai_compat.set_client(FakeOpenAI(ServerError("boom")))
    with pytest.raises(ServerError):
        bedrock.structured("m", "sys", "hi", Thing, "record_thing")


# ---------- Anthropic ----------

class FakeAnthropic:
    def __init__(self, *responses):
        self.messages = Recorder(*responses)


def an_reply(blocks, stop="end_turn", usage=(40, 9)):
    return {"content": blocks, "stop_reason": stop, "usage": {"input_tokens": usage[0], "output_tokens": usage[1]}}


def test_anthropic_translates_both_ways(anthropic_provider):
    fake = FakeAnthropic(an_reply([{"type": "text", "text": "ok"},
                                   {"type": "tool_use", "id": "tu_1", "name": "record_thing", "input": {"name": "q", "count": 1}}],
                                  stop="tool_use"))
    anthropic_api.set_client(fake)
    r = bedrock.converse("claude-x", "sys", HISTORY, tools=[TOOL], max_tokens=64, tool_choice={"tool": {"name": "record_thing"}})
    kw = fake.messages.calls[0]
    assert kw["system"] == "sys" and kw["max_tokens"] == 64
    assert kw["tools"] == [{"name": "record_thing", "description": "d", "input_schema": {"type": "object"}}]
    assert kw["tool_choice"] == {"type": "tool", "name": "record_thing"}
    assert kw["messages"][1]["content"][1] == {"type": "tool_use", "id": "c1", "name": "record_thing", "input": {"name": "x"}}
    assert kw["messages"][2]["content"][0] == {"type": "tool_result", "tool_use_id": "c1", "is_error": True,
                                              "content": "count missing"}
    assert r.text == "ok" and r.tool_uses[0]["toolUseId"] == "tu_1"
    assert (r.stop_reason, r.input_tokens, r.output_tokens) == ("tool_use", 40, 9)


def test_anthropic_structured_retry_loop(anthropic_provider):
    fake = FakeAnthropic(an_reply([{"type": "tool_use", "id": "a", "name": "record_thing", "input": {"name": "x"}}], "tool_use"),
                         an_reply([{"type": "tool_use", "id": "b", "name": "record_thing", "input": {"name": "x", "count": 5}}],
                                  "tool_use"))
    anthropic_api.set_client(fake)
    out, usage = bedrock.structured("claude-x", "sys", "hi", Thing, "record_thing")
    assert out.count == 5 and usage.output_tokens == 18
    assert fake.messages.calls[1]["messages"][2]["content"][0]["tool_use_id"] == "a"


# ---------- embeddings ----------

class FakeEmbeddings:
    def __init__(self, dims: int):
        self.dims, self.calls = dims, []

    def create(self, **kw):
        self.calls.append(kw)
        data = [{"index": i, "embedding": [0.1] * self.dims} for i in range(len(kw["input"]))][::-1]  # any order
        return {"data": data, "usage": {"prompt_tokens": 3 * len(kw["input"])}}


@pytest.fixture
def openai_embed(monkeypatch):
    monkeypatch.setattr(config, "EMBED_PROVIDER", "openai")
    monkeypatch.setattr(config, "EMBED_MODEL_ID", "mxbai-embed-large")
    yield
    embed.set_client(None)


def test_embeddings_batch_and_count_tokens(openai_embed):
    fake = FakeEmbeddings(1024)
    embed.set_client(type("C", (), {"embeddings": fake})())
    vecs, tokens = embed.embed_with_usage([f"t{i}" for i in range(130)])
    assert len(vecs) == 130 and all(len(v) == 1024 for v in vecs) and tokens == 390
    assert [len(c["input"]) for c in fake.calls] == [64, 64, 2]
    assert "dimensions" not in fake.calls[0]


def test_embedding_dimensions_sent_only_when_asked(openai_embed, monkeypatch):
    monkeypatch.setattr(config, "EMBED_SEND_DIMENSIONS", True)
    fake = FakeEmbeddings(1024)
    embed.set_client(type("C", (), {"embeddings": fake})())
    embed.embed(["x"])
    assert fake.calls[0]["dimensions"] == 1024


def test_embedding_dimension_mismatch_names_the_model(openai_embed):
    embed.set_client(type("C", (), {"embeddings": FakeEmbeddings(768)})())
    with pytest.raises(ValueError, match="mxbai-embed-large returned 768 values"):
        embed.embed(["x"])


# ---------- OCR ----------

def test_tesseract_image_to_data_is_grouped_into_lines():
    data = {  # pytesseract.image_to_data(..., output_type=Output.DICT), trimmed
        "level": [1, 4, 5, 5, 4, 5, 5],
        "block_num": [0, 1, 1, 1, 1, 1, 1], "par_num": [0, 1, 1, 1, 1, 1, 1], "line_num": [0, 1, 1, 1, 2, 2, 2],
        "text": ["", "", "Visit", "9.", "", "Pain", " "],
        "conf": [-1, -1, 90, 80, -1, 70, -1],
        "left": [0, 0, 100, 160, 0, 100, 0], "top": [0, 0, 200, 202, 0, 240, 0],
        "width": [0, 0, 50, 20, 0, 40, 0], "height": [0, 0, 20, 18, 0, 20, 0],
    }
    lines = tesseract_lines(data, 1000, 2000)
    assert [ln.text for ln in lines] == ["Visit 9.", "Pain"]
    assert lines[0].confidence == pytest.approx(0.85)
    assert lines[0].bbox == pytest.approx((0.1, 0.1, 0.08, 0.01))


def test_cache_keeps_providers_apart(tmp_path):
    class Named(FakeOcr):
        def __init__(self, name, text):
            super().__init__([OcrLine(text, 0.9, (0, 0, 1, 1))])
            self.name = name

    textract, tess = Named("textract", "from textract"), Named("tesseract", "from tesseract")
    a, b = CachedOcr(textract, tmp_path), CachedOcr(tess, tmp_path)
    png = b"\x89PNG same image"
    assert a.ocr_image(png)[0].text == "from textract"
    assert b.ocr_image(png)[0].text == "from tesseract"  # not served from textract's cache
    assert a.ocr_image(png)[0].text == "from textract" and a.hits == 1 and textract.calls == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["tesseract", "textract"]


def test_unknown_providers_are_rejected(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "nope")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        bedrock.converse("m", "s", [])
    monkeypatch.setattr(config, "OCR_PROVIDER", "nope")
    with pytest.raises(ValueError, match="OCR_PROVIDER"):
        ocr.get_provider()
