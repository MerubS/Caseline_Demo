"""Page classification with the small model (EXT-1)."""
from .. import bedrock, config, prompts
from .types import ClassFromModel, PageClass

MAX_CHARS = 4000
PROMPT = "classify_v1"


def classify_page(text: str, prev: PageClass | None) -> PageClass:
    """Type, date, author and continuation of one page. Sends at most the first 4,000 characters."""
    prompt = prompts.load(PROMPT)
    if prev is None:
        context = "Previous page: none (this is the first page of the batch)."
    else:
        context = "Previous page's classification: " + prev.model_dump_json(include=set(ClassFromModel.model_fields))
    user = f"{context}\n\nThis page's text:\n<page>\n{text[:MAX_CHARS]}\n</page>"
    out, usage = bedrock.structured(config.CLASSIFY_MODEL_ID, prompt.text, user, ClassFromModel, "record_page_class",
                                    max_tokens=600)
    return PageClass(**out.model_dump(), prompt_version=prompt.version, model_id=usage.model_id,
                     input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, cost_usd=bedrock.usage_cost(usage))
