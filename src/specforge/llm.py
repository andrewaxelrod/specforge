"""Model factories — the ONE place ChatAnthropic / Voyage instances are built.

Centralising construction keeps the load-bearing gotchas in a single spot:

  * `generate_research_query` runs adaptive extended thinking, which FORCES
    temperature=1 and rejects any explicit `temperature`/`top_p`/`top_k`
    (hard 400 on Opus 4.7/4.8). So that instance passes NO temperature at all.
  * The `judge` runs structured output, which routes through forced tool
    calling in `langchain-anthropic` — prohibited under thinking → runtime
    `OutputParserException`. So the judge instance has thinking OFF, temp 0.

Per §4: `.with_retry()` on the model owns transient in-node LLM errors; node
`RetryPolicy` is reserved for infra (only `deep_research` uses one). Applying
both to one call double-retries, so the Claude nodes rely on `.with_retry()`
only and carry no node RetryPolicy.
"""

from __future__ import annotations

from typing import Any

from langchain_anthropic import ChatAnthropic

from . import config


def message_text(response: Any) -> str:
    """Extract plain text from a chat response, robust across content shapes.

    Non-thinking calls return `content` as a `str`. Thinking-enabled calls (node
    2) return a list of content blocks (thinking + text); we keep only the text
    blocks. Falls back to `str(content)` for any unexpected shape.
    """
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)

# One retry layer for transient Anthropic errors (429/5xx/network). Nodes wrap
# their model in this; they do NOT also get a graph-level RetryPolicy (§4).
_LLM_RETRY_KWARGS = {"stop_after_attempt": 3}


def generate_research_query_model() -> ChatAnthropic:
    """Node 2 — Opus with adaptive thinking + effort:high. NO temperature (§4)."""
    return ChatAnthropic(
        model=config.GENQ_MODEL,
        max_tokens=config.GENQ_MAX_TOKENS,
        thinking=config.GENQ_THINKING,  # {"type": "adaptive"} — NOT budget_tokens
        output_config=config.GENQ_OUTPUT_CONFIG,  # {"effort": "high"} — depth knob
        # NO temperature / top_p / top_k — any non-default value → 400 with thinking on.
    ).with_retry(**_LLM_RETRY_KWARGS)


def draft_model() -> ChatAnthropic:
    """Node 4 — Sonnet, temp 0.6, thinking off."""
    return ChatAnthropic(
        model=config.DRAFT_MODEL,
        temperature=config.DRAFT_TEMPERATURE,
        max_tokens=config.DRAFT_MAX_TOKENS,
    ).with_retry(**_LLM_RETRY_KWARGS)


def judge_model() -> ChatAnthropic:
    """Node 5 — Opus, thinking OFF (required for structured output).

    Returns the raw model; the judge node calls `.with_structured_output(...)`
    on it. Thinking MUST stay off here or forced tool calling raises
    `OutputParserException`.

    NO temperature: Opus 4.8 DEPRECATED the `temperature` param — passing ANY
    value (even 0) returns a hard 400 (`temperature is deprecated for this
    model`), verified live. The spec's "temp 0 for reproducibility" is no longer
    settable on this model; determinism now rides on thinking-off + forced
    structured output, which keeps the grading verdict stable enough for the
    single-rep eval (§9). Sonnet 4.6 still accepts temperature (draft/revise).
    """
    return ChatAnthropic(
        model=config.JUDGE_MODEL,
        max_tokens=config.JUDGE_MAX_TOKENS,
    )


def revise_model() -> ChatAnthropic:
    """Node 6 — Sonnet, temp 0.3, thinking off."""
    return ChatAnthropic(
        model=config.REVISE_MODEL,
        temperature=config.REVISE_TEMPERATURE,
        max_tokens=config.REVISE_MAX_TOKENS,
    ).with_retry(**_LLM_RETRY_KWARGS)


def embeddings():
    """Voyage `voyage-3.5` embeddings for retrieve + build_index (§6).

    Imported lazily so that importing `specforge.llm` for the Claude factories
    does not require `langchain-voyageai` to be installed.
    """
    from langchain_voyageai import VoyageAIEmbeddings

    return VoyageAIEmbeddings(model=config.EMBEDDING_MODEL)
