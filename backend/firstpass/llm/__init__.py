"""Model providers behind one call (decision 0007). Callers use `bedrock.converse` / `bedrock.structured` with
Converse-shaped messages; `config.LLM_PROVIDER` picks Bedrock, an OpenAI-compatible server (OpenAI, Ollama) or
Anthropic. The adapters here translate Converse <-> each provider and back. Never log prompts or page text."""
