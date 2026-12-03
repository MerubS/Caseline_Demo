"""The review run (AGT-1 to AGT-9): rule checks first, then a tool-use loop with the frontier model.

One run holds both. The rule checks write their findings and steps into the run and commit, so a later agent failure
never loses them. The agent then confirms, sharpens or downgrades those findings and adds the ones that need reading.
Every tool call is a trace step (AGT-7). Limits on steps, tokens and wall-clock time end the run as `limited` with
everything kept (AGT-6); a model failure ends it as `failed`. Logs carry ids, counts and error types, never text (SEC-5).
"""
import json
import logging
import time

from .. import bedrock, config, db, prompts
from ..db.repo import audit, runs
from ..rules.run import RULES_VERSION, newer_rules_batch, run_rules_in
from .tools import SPECS, Toolbox, ToolError

log = logging.getLogger(__name__)

PROMPT = "agent_v2"
MAX_REPLY_TOKENS = 4096


def create_review_run(conn, claim_id: str, batch_id: str | None) -> str:
    """A `running` review run with its full configuration (EVAL-9), so a caller can return its id at once."""
    return runs.create_run(conn, claim_id, batch_id, {
        "type": "review", "rules_version": RULES_VERSION, "prompt_version": PROMPT, "model": config.AGENT_MODEL_ID,
        "max_steps": config.AGENT_MAX_STEPS, "max_tokens": config.AGENT_MAX_TOKENS, "timeout_s": config.AGENT_TIMEOUT_S})


def _summary(args: dict) -> dict:
    """The step input as stored: the arguments, with long text shortened (quotes stay in the findings)."""
    def short(v):
        if isinstance(v, str):
            return v if len(v) <= 160 else v[:157] + "..."
        if isinstance(v, list):
            return [short(x) for x in v[:5]]
        if isinstance(v, dict):
            return {k: short(x) for k, x in v.items()}
        return v
    return short(args or {})


def run_review(claim_id: str, batch_id: str | None = None, run_id: str | None = None) -> str:
    """Runs the whole review and returns the run id. The outcome is the run's status (done, limited or failed)."""
    with db.tx() as c:
        if not c.execute("SELECT 1 FROM claims WHERE id = %s", (claim_id,)).fetchone():
            raise LookupError(f"claim {claim_id} not found")
        # Batches run in order: reviewing an earlier batch after a later one would raise resolved records again.
        if batch_id and (newer := newer_rules_batch(c, claim_id, batch_id)):
            raise ValueError(f"batch {batch_id} is older than batch {newer}, which already has a run; batches run in order")
        run_id = run_id or create_review_run(c, claim_id, batch_id)
        audit.log(c, claim_id, "agent", "review.start", "run", run_id,
                  {"batch_id": batch_id, "model": config.AGENT_MODEL_ID, "prompt_version": PROMPT})
    try:
        with db.tx() as c:  # committed on its own: rule findings survive whatever the agent does
            run_rules_in(c, claim_id, batch_id, run_id, finish=False)
    except Exception as e:
        log.error("review run %s: rule checks failed: %s", run_id, type(e).__name__)
        _finish(claim_id, run_id, "failed", 0, 0, 0.0, 0)
        return run_id

    tools = Toolbox(claim_id, run_id, batch_id)
    usage = bedrock.Usage(config.AGENT_MODEL_ID)
    status, steps = _loop(tools, usage)
    embed = bedrock.Usage(config.EMBED_MODEL_ID, tools.embed_tokens, 0)
    cost = round(bedrock.usage_cost(usage) + bedrock.usage_cost(embed), 6)
    _finish(claim_id, run_id, status, usage.input_tokens + usage.output_tokens + tools.embed_tokens, usage.input_tokens,
            cost, steps)
    return run_id


def _finish(claim_id: str, run_id: str, status: str, tokens: int, input_tokens: int, cost: float, steps: int) -> None:
    with db.tx() as c:
        runs.finish_run(c, run_id, status, tokens, cost)
        audit.log(c, claim_id, "agent", f"review.{status}", "run", run_id,
                  {"tokens": tokens, "input_tokens": input_tokens, "cost_usd": cost, "agent_steps": steps})
    log.info("review run %s claim %s: %s, %d agent steps, %d tokens", run_id, claim_id, status, steps, tokens)


def _loop(tools: Toolbox, usage: bedrock.Usage) -> tuple[str, int]:
    """The tool-use loop. Returns (status, agent steps)."""
    system = prompts.load(PROMPT).text
    summary_text, _ = tools.t_get_claim_summary()
    findings_text, _ = tools.t_list_findings()
    if tools.batch_id:  # a repeat review (INC-1): start from what the batch added
        intro = (f"{tools.batch_digest()}\n\nClaim summary:\n{summary_text}\n\nCurrent findings (this run's rule checks "
                 f"and earlier runs):\n{findings_text}\n\nFocus on the new material and the findings it touches: "
                 "confirm or downgrade new 'Check:' findings, raise what the new records show, and resolve your own "
                 "earlier findings that the new records answer. Then call finish.")
    else:
        intro = (f"Claim summary:\n{summary_text}\n\nOpen findings (from the rule checks and earlier runs):\n"
                 f"{findings_text}\n\nReview the claim as your instructions describe, then call finish.")
    messages = [{"role": "user", "content": [{"text": intro}]}]
    started = time.monotonic()
    steps = 0
    while True:
        if steps >= config.AGENT_MAX_STEPS:
            return "limited", steps
        if usage.input_tokens + usage.output_tokens >= config.AGENT_MAX_TOKENS:
            return "limited", steps
        if time.monotonic() - started >= config.AGENT_TIMEOUT_S:
            return "limited", steps
        t0 = time.perf_counter()
        try:
            reply = bedrock.converse(config.AGENT_MODEL_ID, system, messages, tools=SPECS, max_tokens=MAX_REPLY_TOKENS)
        except Exception as e:  # the SDK has already retried; the rule findings stay
            log.error("review run %s: model call failed: %s", tools.run_id, type(e).__name__)
            return "failed", steps
        model_ms = round((time.perf_counter() - t0) * 1000)
        usage.add(reply)
        messages.append({"role": "assistant", "content": reply.raw_content})
        if not reply.tool_uses:
            return "done", steps  # the model stopped without calling finish
        results, finished = [], False
        for i, use in enumerate(reply.tool_uses):
            if steps >= config.AGENT_MAX_STEPS:
                return "limited", steps
            name, args = use.get("name", ""), use.get("input") or {}
            if isinstance(args, str):  # a provider that passed the arguments through unparsed
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            t1 = time.perf_counter()
            try:
                out, summary = tools.call(name, args)
                ok = True
            except ToolError as e:
                out, summary, ok = f"Error: {e}", f"error: {e}"[:200], False
            except Exception as e:  # a bug in a tool: tell the model, keep going, log the type only
                log.error("review run %s: tool %s failed: %s", tools.run_id, name, type(e).__name__)
                out, summary, ok = f"Error: the tool failed ({type(e).__name__}); try another approach.", \
                    f"error: {type(e).__name__}", False
            steps += 1
            # The model call's tokens and time go on the first step of its reply.
            first = i == 0
            with db.tx() as c:
                runs.add_step(c, tools.run_id, name, _summary(args), summary[:200],
                              reply.input_tokens + reply.output_tokens if first else 0,
                              round((time.perf_counter() - t1) * 1000) + (model_ms if first else 0))
            results.append({"toolResult": {"toolUseId": use.get("toolUseId", ""), "content": [{"text": out}],
                                           "status": "success" if ok else "error"}})
            finished = finished or (name == "finish" and ok)
        messages.append({"role": "user", "content": results})
        if finished:
            return "done", steps
