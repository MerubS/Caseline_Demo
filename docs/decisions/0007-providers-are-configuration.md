# 0007: Providers are configuration

**Status:** Implemented in `backend/firstpass/llm/`. The live health check is pending.

## Context

The AWS account cannot invoke Bedrock models yet, and Textract needs credentials. The pipeline still has to run end to end, and evals have to run on real models, without waiting for AWS. Later the hosted demo should move to Bedrock and Textract without code changes.

## Options

1. **Wait for AWS.** No progress on extraction quality until access arrives.
2. **Rewrite the callers for another SDK.** Every module that calls a model changes, and the Bedrock path would rot.
3. **Keep one internal call format and translate at the edge.** This is the choice.

## Decision

All model calls keep the Bedrock Converse format: messages with text, tool-use and tool-result blocks, tools as `toolSpec`, and one `Reply` shape. `bedrock.converse` dispatches on `LLM_PROVIDER`:

- `bedrock`: Bedrock Converse.
- `openai`: any OpenAI-compatible Chat Completions server, including OpenAI's API and a local Ollama.
- `anthropic`: the Anthropic Messages API.

Embeddings (`EMBED_PROVIDER`) and OCR (`OCR_PROVIDER`: Textract, Tesseract) are chosen the same way. Classification, extraction, ingest and the agent do not change.

- **Structured output:** this keeps working on weaker models. When a provider rejects a forced tool choice, or returns no tool call, the call falls back to asking for JSON and parsing it, once per model, and the fallback is logged.
- **Embedding size:** embeddings must have exactly 1024 values to fit the schema. Any other size fails loudly with the model's name, so nothing is stored at the wrong size.

## Consequences

- **Model choice is now a settings change (MOD-1).** That includes comparing a hosted model with a local one in evals (MOD-2).
- **Tests cover each provider's translation with fake clients.** No network calls run in CI (MOD-4).
- **Local models are slower and weaker at tool calls.** Worker counts drop automatically for a localhost server, and the JSON fallback covers models that cannot call tools.
- **The OCR cache keeps providers apart.** Each provider has its own folder, so Textract and Tesseract results never mix.

## Evidence

To be added: the output of `python -m firstpass.llm check` for each setup, and the eval results per provider.
