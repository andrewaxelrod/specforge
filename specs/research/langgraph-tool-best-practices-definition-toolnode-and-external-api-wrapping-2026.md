# LangGraph Tool Best Practices: Definition, ToolNode, and External API Wrapping (2026)

> **Stack:** LangGraph + LangChain (`langchain-anthropic`) + LangSmith + FAISS, Perplexity Sonar API.
> **Scope:** Current stable releases as of mid-2026. All deprecated pre-1.0 `LLMChain`/`AgentExecutor` patterns are excluded.
> **⚠️ Flux notice:** LangChain/LangGraph have been actively refactoring documentation and APIs through 2025–2026. The `python.langchain.com` docs site has migrated; the canonical tool how-to now lives at `langchain-ai.github.io/langgraph/how-tos/tool-calling/`. Verify current class locations via the reference docs before pinning imports.

***

## 1. The `@tool` Decorator and `StructuredTool`

### Import path (confirmed current)

```python
from langchain_core.tools import tool, StructuredTool  # ✅ langchain-core ≥ 0.3
```

Both `tool` and `StructuredTool` live in `langchain_core.tools`. **Do not use** the legacy `langchain.tools` path for new code — it re-exports from `langchain_core` but is an unnecessary indirection that invites import confusion.[^1]

### `@tool` decorator

The `@tool` decorator is the simplest way to create a tool. It introspects the function's type annotations and docstring to auto-generate the JSON schema that the model sees.[^2]

```python
from langchain_core.tools import tool

@tool
def save_spec(path: str, content: str) -> str:
    """Write a Markdown specification to disk.

    Args:
        path: Relative or absolute filesystem path to write (e.g. 'specs/v1.md').
        content: Full Markdown content to write to the file.

    Returns:
        Confirmation string including the number of bytes written.
    """
    import pathlib
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Saved {len(content)} bytes to {p.resolve()}"
```

**Key docstring conventions the model reads:** The model receives the tool's `description` field (sourced from the docstring) in every API call. A vague docstring means the model will misuse or skip the tool. Best practices:[^3]
- First line: imperative summary of what the tool *does*.
- `Args:` section: one line per parameter describing acceptable values, formats, and constraints — not just types.
- `Returns:` section: describe the return shape so the model knows what to expect.
- Pass `parse_docstring=True` to `@tool` to parse a Google-style `Args:` block into per-field descriptions in the schema:[^2]

```python
@tool("save_spec", parse_docstring=True)
def save_spec(path: str, content: str) -> str:
    """Write a Markdown spec to disk.

    Args:
        path: Target file path relative to the working directory, e.g. 'specs/v1.md'.
        content: Full Markdown content of the specification.
    """
    ...
```

### Explicit Pydantic args schema

For production tools, declare an explicit `args_schema`. This guarantees validation before execution and gives the model richer per-field descriptions via `Field`:[^4][^2]

```python
from pydantic import BaseModel, Field
from langchain_core.tools import tool

class SaveSpecInput(BaseModel):
    """Input schema for the save_spec tool."""
    path: str = Field(
        description="Relative path for the output file, e.g. 'specs/feature_v1.md'."
    )
    content: str = Field(
        description="Full Markdown content to write. Must start with a level-1 heading."
    )

@tool("save_spec", args_schema=SaveSpecInput)
def save_spec(path: str, content: str) -> str:
    """Write a Markdown specification file to disk."""
    import pathlib
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"Saved {len(content)} bytes to {p.resolve()}"
```

### `StructuredTool.from_function`

`StructuredTool` is the explicit form of the same abstraction. It separates the sync `func` from an optional async `coroutine`, making mixed sync/async wiring explicit:[^5]

```python
from langchain_core.tools import StructuredTool

structured_save_spec = StructuredTool.from_function(
    func=save_spec_sync,
    coroutine=save_spec_async,   # optional: provide async version
    name="save_spec",
    description="Write a Markdown specification file to disk.",
    args_schema=SaveSpecInput,
    handle_tool_error=True,
)
```

### Return value conventions

- **Plain `str`** — the default. `ToolNode` wraps it in a `ToolMessage` with `content=str(result)`.[^2]
- **`content_and_artifact`** — set `response_format="content_and_artifact"` and return a `(str, Any)` tuple. The `str` goes into `ToolMessage.content` (shown to the model); the `Any` goes into `ToolMessage.artifact` (available to downstream nodes, not shown to model). Use this to preserve raw structured data (e.g., citation dicts) while sending a clean summary to the LLM.[^6]
- **`Command`** — return a `langgraph.types.Command` object to update graph state directly from within a tool. Requires either `ToolNode` or a custom tool-executing node that handles `Command` objects.[^2]

***

## 2. Sync vs Async Tools

### The core rule

> **If your tool makes any I/O call that can take >10 ms — especially an external HTTP API — make it async.**

LangGraph's `ToolNode` fully supports both sync and async tools and will call the async path (`tool.coroutine`) when the graph is run with `ainvoke`/`astream`. When `ToolNode` runs under an `async` event loop, it uses `asyncio.gather` to execute multiple concurrent tool calls in parallel. A sync-only tool called inside an async `ToolNode` will fall back to a thread executor to avoid blocking the event loop, but that adds overhead.[^7][^8][^1][^2]

**Slow external HTTP APIs (like Perplexity Deep Research, which can take 2–5+ minutes):** always implement as `async def`. If you use `StructuredTool`, pass the async function to `coroutine=`; if you use `@tool`, define the function with `async def` — the decorator correctly sets `.coroutine` in current `langchain_core`:[^9][^7]

```python
from langchain_core.tools import tool
import httpx

@tool
async def deep_research(query: str) -> str:
    """Perform a deep web research query using the Perplexity Sonar API."""
    async with httpx.AsyncClient(timeout=600.0) as client:
        ...
```

⚠️ **Flux note:** In early versions of `langchain-core` (pre-0.2), the `@tool` decorator on an `async def` did not properly populate `.coroutine`. This was a known issue. Current versions (0.3+) handle this correctly, but if you see sync fallback behavior in `ToolNode`, confirm with `assert tool_obj.coroutine is not None`.[^10]

### Practical guidance for this agent

| Tool | I/O type | Recommended style |
|------|----------|-------------------|
| `save_spec` | Local disk write, <1 ms | Sync `def` is fine; async adds no benefit |
| `deep_research` (Perplexity) | External HTTPS, 2–300 s | **Async `async def` required** |

For the graph itself: if `deep_research` is a node call, use `graph.ainvoke()` throughout. Mixing sync nodes with async tools in the same graph is legal but requires care.

***

## 3. `bind_tools`, `ToolNode`, and `tools_condition` in LangGraph

### `bind_tools`

`model.bind_tools(tools)` attaches JSON-schema representations of your tool list to every call made through that model instance. The model then returns structured `tool_calls` in the `AIMessage` instead of plain text when it decides to invoke a tool.[^11][^2]

```python
from langchain.chat_models import init_chat_model
from langgraph.prebuilt import ToolNode

tools = [save_spec, deep_research]
model = init_chat_model("claude-sonnet-4-20250514", model_provider="anthropic")
model_with_tools = model.bind_tools(tools)
```

Useful `bind_tools` kwargs:
- `parallel_tool_calls=False` — disable parallel calls (Anthropic supports this); useful if tools have ordering dependencies.[^2]
- `tool_choice={"type": "tool", "name": "save_spec"}` — force a specific tool. Use with `return_direct=True` on the tool to avoid infinite loops.[^2]

### `ToolNode`

`ToolNode` is a prebuilt LangGraph node (`langgraph.prebuilt.ToolNode`) that reads `tool_calls` from the last `AIMessage` in the state, executes the tools in parallel, and appends `ToolMessage` results back to the state's `messages` list.[^12][^1]

```python
from langgraph.prebuilt import ToolNode

tool_node = ToolNode(
    tools,
    handle_tool_errors=True,   # default: returns ToolMessage with status='error' on exceptions
    messages_key="messages",   # default
)
```

`handle_tool_errors` options:[^2]
- `True` (default): catches all exceptions, returns a `ToolMessage` with `status='error'` and the error text.
- `False`: exceptions propagate and terminate the graph.
- `str`: returns a fixed custom error string.
- `Callable[[Exception], str]`: custom error formatter.
- `type[Exception]` or `tuple`: only catch specific exception types.

### `tools_condition`

`tools_condition` is a prebuilt routing function (`langgraph.prebuilt.tools_condition`) that returns `"tools"` if the last message contains tool calls, or `"__end__"` if not:[^13]

```python
from langgraph.prebuilt import tools_condition

graph_builder.add_conditional_edges(
    "llm",
    tools_condition,
    {"tools": "tools", "__end__": END},
)
```

### Full minimal ReAct graph wiring

```python
from langchain.chat_models import init_chat_model
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode, tools_condition

tools = [save_spec, deep_research]
model = init_chat_model("claude-sonnet-4-20250514", model_provider="anthropic")
model_with_tools = model.bind_tools(tools)

def call_model(state: MessagesState):
    return {"messages": [model_with_tools.invoke(state["messages"])]}

tool_node = ToolNode(tools, handle_tool_errors=True)

builder = StateGraph(MessagesState)
builder.add_node("llm", call_model)
builder.add_node("tools", tool_node)
builder.add_edge(START, "llm")
builder.add_conditional_edges("llm", tools_condition)
builder.add_edge("tools", "llm")
graph = builder.compile()
```

### How tool calls flow through the graph

1. User message enters the `"llm"` node.
2. `model_with_tools.invoke()` returns an `AIMessage` with zero or more `tool_calls` attached.
3. `tools_condition` inspects `state["messages"][-1].tool_calls`; routes to `"tools"` or `END`.
4. `ToolNode` executes each tool call (in parallel if multiple), appending `ToolMessage` results.
5. An unconditional edge returns to `"llm"`.
6. The model sees the tool results and either calls more tools or responds with a final answer.

***

## 4. Tool Template A: `save_spec` (Local File Write)

```python
import pathlib
from pydantic import BaseModel, Field
from langchain_core.tools import tool


class SaveSpecInput(BaseModel):
    """Arguments for writing a Markdown specification to disk."""

    path: str = Field(
        description=(
            "Relative or absolute path for the output file, e.g. 'specs/feature_v1.md'. "
            "Parent directories will be created automatically."
        )
    )
    content: str = Field(
        description=(
            "Complete Markdown content to write. Should begin with a level-1 heading. "
            "No length limit, but must be valid UTF-8 text."
        )
    )


@tool("save_spec", args_schema=SaveSpecInput, parse_docstring=False)
def save_spec(path: str, content: str) -> str:
    """Write a Markdown specification file to disk.

    Use this tool whenever you have finalized a specification and need to
    persist it as a .md file for downstream consumption. Do not call this
    for draft content — only call it when the spec is complete.
    """
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    byte_count = len(content.encode("utf-8"))
    return f"✅ Saved {byte_count} bytes to {p.resolve()}"
```

**Design notes:**
- Sync is appropriate here: disk I/O is fast and does not block an event loop meaningfully for one file at a time.
- The docstring explicitly states *when* to call the tool ("finalized", "not draft") — this is the most important signal for Claude-class models.
- Return a human-readable confirmation; the model uses this to confirm success before continuing.
- `handle_tool_errors=True` on `ToolNode` will catch `PermissionError`, `OSError`, etc. and return them as `ToolMessage(status='error')`.

***

## 5. Wrapping the Perplexity Sonar Deep Research API as a Tool

### Confirmed Perplexity Sonar API schema (as of June 2026)

**Endpoint:** `POST https://api.perplexity.ai/v1/sonar`[^14]

**Request body** (`ApiChatCompletionsRequest`, required fields bolded):

| Parameter | Type | Values / Notes |
|-----------|------|----------------|
| **`model`** | `string` | `"sonar-deep-research"` (also: `"sonar"`, `"sonar-pro"`, `"sonar-reasoning-pro"`) |
| **`messages`** | `array` | Array of `{role, content}` objects; roles: `system`, `user`, `assistant`, `tool` |
| `reasoning_effort` | `string \| null` | `"minimal"`, `"low"`, `"medium"`, `"high"` — controls depth of reasoning phase[^15] |
| `search_recency_filter` | `string \| null` | `"hour"`, `"day"`, `"week"`, `"month"`, `"year"` — relative recency filter[^14] |
| `search_mode` | `string \| null` | `"web"` (default), `"academic"`, `"sec"` — source type filter[^14] |
| `search_domain_filter` | `array[string] \| null` | Allowlist/denylist of domains (prefix `-` to exclude)[^14] |
| `max_tokens` | `integer \| null` | Max completion tokens (1–128000)[^14] |
| `stream` | `boolean \| null` | Default `false`; set `true` for SSE streaming[^14] |
| `web_search_options` | `object \| null` | `{search_context_size: "low"/"medium"/"high", search_type: "fast"/"pro"/"auto"}` |

⚠️ **Flux note:** `reasoning_effort` was added to the production API in June 2025 alongside async mode. Values `"minimal"`, `"low"`, `"medium"`, `"high"` are confirmed in the OpenAPI spec. The older `"default"` value seen in third-party aggregators is not in the official spec — use `null` (omit) for the default behavior. **Confirm against the live OpenAPI at `https://docs.perplexity.ai/api-reference/sonar-post` before deployment.**[^16][^15][^14]

**Response body** (`CompletionResponse`):

| Field | Type | Notes |
|-------|------|-------|
| `id` | `string` | Unique completion ID |
| `model` | `string` | Model used |
| `choices` | `array` | `choices.message.content` — the generated answer text |
| `citations` | `array[string] \| null` | **Array of URL strings** used as sources[^14] |
| `search_results` | `array \| null` | Array of `{title, url, date, last_updated, snippet}` objects[^14] |
| `usage` | `object` | `{prompt_tokens, completion_tokens, reasoning_tokens, num_search_queries, cost {...}}` |

**Citations shape:** As of June 2025, each citation entry in `citations` is a plain URL string. The richer `search_results` array provides `title`, `url`, `date`, and `snippet` per source. Index `citations[i]` corresponds to inline `[i+1]` references in the model's text output.[^15][^14]

### Tool Template B: `deep_research` (Perplexity Sonar external API)

```python
import os
import httpx
from typing import Literal, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import tool


class DeepResearchInput(BaseModel):
    """Arguments for running a Perplexity Sonar Deep Research query."""

    query: str = Field(
        description=(
            "The full research question or task description. Be specific: "
            "include the domain, scope, and any constraints (e.g., time period, "
            "geography, depth required). Longer, more detailed queries produce "
            "better deep research results."
        )
    )
    reasoning_effort: Optional[Literal["minimal", "low", "medium", "high"]] = Field(
        default=None,
        description=(
            "Controls how much reasoning the model applies. "
            "'high' for thorough multi-step research; 'low' for quick lookups. "
            "Omit (null) to use the API default."
        )
    )
    search_recency_filter: Optional[Literal["hour", "day", "week", "month", "year"]] = Field(
        default=None,
        description=(
            "Filter sources by recency. Use 'week' or 'month' for current events; "
            "omit for timeless research."
        )
    )
    search_mode: Optional[Literal["web", "academic", "sec"]] = Field(
        default="web",
        description=(
            "Source type: 'web' for general web, 'academic' for scholarly papers, "
            "'sec' for SEC financial filings."
        )
    )


class Citation(BaseModel):
    url: str
    title: Optional[str] = None
    snippet: Optional[str] = None
    date: Optional[str] = None


class DeepResearchResult(BaseModel):
    answer: str
    citations: list[Citation]
    reasoning_tokens: Optional[int] = None
    num_search_queries: Optional[int] = None


@tool("deep_research", args_schema=DeepResearchInput, response_format="content_and_artifact")
async def deep_research(
    query: str,
    reasoning_effort: Optional[str] = None,
    search_recency_filter: Optional[str] = None,
    search_mode: str = "web",
) -> tuple[str, DeepResearchResult]:
    """Run a comprehensive multi-step web research task using the Perplexity Sonar API.

    Use this tool for questions that require synthesizing information from many
    sources, producing a long-form researched answer with citations. NOT suitable
    for quick factual lookups — use a standard search tool for those.
    Typical latency: 30 seconds to 5 minutes depending on reasoning_effort.

    Returns a (summary_str, DeepResearchResult) tuple. The summary_str is shown
    to the model; the full result with citations is stored as an artifact.
    """
    api_key = os.environ["PERPLEXITY_API_KEY"]
    url = "https://api.perplexity.ai/v1/sonar"

    payload: dict = {
        "model": "sonar-deep-research",
        "messages": [{"role": "user", "content": query}],
        "search_mode": search_mode,
    }
    if reasoning_effort is not None:
        payload["reasoning_effort"] = reasoning_effort
    if search_recency_filter is not None:
        payload["search_recency_filter"] = search_recency_filter

    async with httpx.AsyncClient(timeout=600.0) as client:
        response = await client.post(
            url,
            json=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )

    # Structured error surfacing: surface HTTP errors as ToolException
    if response.status_code != 200:
        from langchain_core.tools import ToolException
        raise ToolException(
            f"Perplexity API error {response.status_code}: {response.text[:500]}"
        )

    data = response.json()
    answer_text: str = data["choices"]["message"]["content"]
    raw_citations: list[str] = data.get("citations") or []
    search_results: list[dict] = data.get("search_results") or []

    # Build Citation objects — merge URL list with search_results for richer provenance
    url_to_meta = {r["url"]: r for r in search_results}
    citations = [
        Citation(
            url=c_url,
            title=url_to_meta.get(c_url, {}).get("title"),
            snippet=url_to_meta.get(c_url, {}).get("snippet"),
            date=url_to_meta.get(c_url, {}).get("date"),
        )
        for c_url in raw_citations
    ]

    usage = data.get("usage", {})
    result = DeepResearchResult(
        answer=answer_text,
        citations=citations,
        reasoning_tokens=usage.get("reasoning_tokens"),
        num_search_queries=usage.get("num_search_queries"),
    )

    # content: brief summary for the model's context window
    content_summary = (
        f"{answer_text[:2000]}{'...[truncated]' if len(answer_text) > 2000 else ''}\n\n"
        f"Sources: {len(citations)} citations"
    )
    return content_summary, result   # (content, artifact) tuple
```

**Design choices explained:**

- **`response_format="content_and_artifact"`**: The full research answer may be 5,000–15,000 tokens. Sending all of it into `ToolMessage.content` blows up Claude's context and costs. The `content` half is a 2,000-character truncated summary; the `artifact` half is the `DeepResearchResult` Pydantic model with all citations intact. Downstream nodes can read `state["messages"][-1].artifact` to access the full result and citation list without bloating the LLM context.[^6][^15]
- **Explicit `ToolException` for HTTP errors**: Rather than letting `httpx.HTTPStatusError` propagate as an opaque exception, wrapping in `ToolException` allows `ToolNode(handle_tool_errors=True)` to format a legible error `ToolMessage` that the model can reason about.[^2]
- **Citation provenance**: The `citations` array from the API is a list of URL strings. The `search_results` array provides `title`, `snippet`, and `date` per URL. Merging them yields full provenance. This is preserved in the artifact even if truncated from the LLM-facing content.[^14]
- **600 s timeout**: Deep Research can take up to 5 minutes. Set `httpx.AsyncClient(timeout=600.0)`.[^15]

***

## 6. Model-Driven Tool Calls vs. Imperative Node Calls: The Decision Rule

This is the most architecturally significant choice in LangGraph agent design. The two patterns:

| Pattern | How it works | Costs |
|---------|-------------|-------|
| **Model-driven** (`bind_tools` + `ToolNode`) | LLM decides when/whether to call the tool; `tools_condition` routes; `ToolNode` executes | Extra LLM call overhead; tool invocation is non-deterministic |
| **Imperative node** (plain Python node that calls the `@tool` function directly) | The graph always calls `tool.invoke(args)` at that graph step; no LLM decision needed | More rigid; developer decides the invocation path |

### Decision rule

**Use model-driven (`bind_tools` + `ToolNode`) when:**
- The tool is *optional*: the LLM must decide whether this capability is needed.
- The tool arguments are derived from the LLM's reasoning over the conversation.
- You want Claude/Anthropic to compose multiple tools across turns.
- You want LangSmith to trace tool calls as proper tool spans.

**Use an imperative node when:**
- The tool call is *mandatory* at that graph step — every execution must call it.
- Arguments are fully determined by the graph state, not the LLM.
- You need deterministic sequencing (e.g., always save spec *after* approval).
- The tool is expensive or side-effectful enough that model discretion is dangerous.

### Recommendation for `save_spec` and `deep_research` in this agent

**`deep_research` → Model-driven (bind_tools + ToolNode)**

Deep Research is the primary capability-augmentation tool: the LLM decides *whether* a deep research pass is needed, *what query* to use, and *which `reasoning_effort`* is appropriate. Making it model-driven gives the agent flexibility to call it zero, one, or multiple times. The async implementation handles latency correctly, and `response_format="content_and_artifact"` keeps the context window clean.[^3][^2]

**`save_spec` → Imperative node (or optionally model-driven)**

Saving a spec is a *terminal side-effect*. In most production agents you want the graph to deterministically save the spec at the end of the workflow — not leave the decision to the model. The recommended pattern:

```python
def save_spec_node(state: MessagesState) -> dict:
    """Imperative node: always saves the spec from the last AIMessage content."""
    last_ai_msg = next(
        m for m in reversed(state["messages"])
        if hasattr(m, "content") and m.type == "ai"
    )
    save_spec.invoke({"path": "output/spec.md", "content": last_ai_msg.content})
    return {}  # no state update needed

builder.add_node("save_spec_node", save_spec_node)
builder.add_edge("llm", "save_spec_node")  # always runs after LLM finalizes
```

*Exception:* If you want the model to choose the filename, include metadata in the spec, or decide whether saving is appropriate at all (interactive scenarios), make it model-driven instead.

**What is gained by each approach:**

| | Model-driven `deep_research` | Imperative `save_spec` |
|--|--|--|
| Gained | LLM composes query, controls effort level, skips if unnecessary | Deterministic execution, no risk of model omitting save, clear audit trail |
| Lost | Execution is non-deterministic; model may reformulate or skip | Cannot adapt filename/content dynamically without additional state |

***

## 7. LangSmith Tracing Integration

LangSmith traces tool calls automatically when `LANGSMITH_TRACING=true` is set — no extra code needed for `@tool`-decorated functions invoked via `ToolNode`. For the imperative `save_spec_node` calling `save_spec.invoke()` directly, you get tracing if the outer graph is traced.[^17]

For the Perplexity API call inside `deep_research`, add LangSmith metadata for cost and provenance tracking:[^18]

```python
import langsmith as ls

@tool("deep_research", args_schema=DeepResearchInput, response_format="content_and_artifact")
@ls.traceable(run_type="tool", name="deep_research", metadata={"provider": "perplexity"})
async def deep_research(...):
    ...
```

Pass `metadata` at invocation time via `config`:

```python
graph.ainvoke(
    {"messages": [HumanMessage(content=user_query)]},
    config={
        "metadata": {"session_id": session_id, "user_id": user_id},
        "tags": ["production"],
    }
)
```

***

## 8. Common Tool-Definition Mistakes

### 1. Vague or missing docstrings

**Bad:**
```python
@tool
def save_spec(path: str, content: str) -> str:
    """Save a file."""
    ...
```
The model has no signal about *when* to call this, what format `content` should be, or that `path` should end in `.md`. This leads to wrong arguments or the tool being ignored entirely.[^3]

### 2. Schema mismatches between args and implementation

Using `@tool` with `parse_docstring=False` and no `args_schema` means the model sees raw Python type annotations. If the annotation is `Optional[str]` but the implementation fails on `None`, you get a runtime error inside the tool. Always use `args_schema` with explicit `Field(description=...)` for any tool with optional params or complex constraints.[^4]

### 3. Sync `def` for slow external calls in async graphs

Defining a multi-second HTTP call as a plain `def` inside `ToolNode` under `ainvoke` will block the thread executor, defeating the purpose of async. The symptom: parallel tool calls serialize. Fix: use `async def` or `StructuredTool(coroutine=...)`.

### 4. `InjectedState` annotation not placed in `args_schema`

If you use `InjectedState` to read graph state inside a tool, the annotation must be inside the Pydantic `args_schema` model (not just as a function parameter), because `ToolNode` inspects the schema to determine which args to inject vs. pass to the model:[^19][^20]

```python
# ✅ Correct
class MyInput(BaseModel):
    query: str
    state: Annotated[MyState, InjectedState]  # inside schema

@tool(args_schema=MyInput)
def my_tool(query: str, state: MyState) -> str: ...
```

⚠️ **Known issue (flux):** Using a typed custom state class (e.g., `AgentState`) with `InjectedState` under `langgraph dev` CLI sometimes triggers validation errors. Workaround: use `Annotated[dict, InjectedState]` in the schema and cast inside the tool.[^20]

### 5. Not handling `ToolException` vs. raw exceptions

Raising a bare `Exception` in a tool with `handle_tool_errors=True` produces a generic error message in the `ToolMessage`. Raise `langchain_core.tools.ToolException` with a specific message so the model understands what failed and can adapt:[^2]

```python
from langchain_core.tools import ToolException
raise ToolException("API rate limit exceeded; retry after 60 seconds.")
```

### 6. Return type not matching `response_format`

If you set `response_format="content_and_artifact"` on a `@tool` but the function returns a plain `str` instead of a `(str, Any)` tuple, `ToolNode` will raise a `ValueError` at runtime. The content/artifact split must be consistent with the declared `response_format`.[^6]

### 7. Forcing parallel tool calls on tools with state dependencies

`ToolNode` executes concurrent tool calls with `asyncio.gather`. If `save_spec` writes to the same path that another tool reads, parallel execution creates a race condition. Use `model.bind_tools(tools, parallel_tool_calls=False)` to force sequential execution, or design tools to be idempotent.[^2]

### 8. Not setting a timeout on long-running external HTTP calls

The Perplexity Deep Research API can run for 2–5 minutes. Without an explicit timeout, `httpx.AsyncClient` uses a short default (5 s) and the call will time out silently. Set `timeout=600.0` explicitly.[^21][^15]

***

## 9. Version-Specific Notes and Caveats

| Item | Status | Note |
|------|--------|------|
| `from langchain_core.tools import tool` | ✅ Stable | Canonical import path as of langchain-core 0.3+ |
| `from langgraph.prebuilt import ToolNode, tools_condition` | ✅ Stable | Confirmed in langgraph.prebuilt reference[^13][^1] |
| `parse_docstring=True` on `@tool` | ✅ Stable | Google-style `Args:` section parsed into field descriptions |
| `response_format="content_and_artifact"` | ✅ Stable | On `BaseTool`; confirmed in langchain-core reference[^6] |
| `InjectedState` in Pydantic `args_schema` | ⚠️ In flux | Known CLI validation bug; use `dict` type as workaround[^20] |
| `reasoning_effort` on Perplexity API | ✅ Confirmed | Values: `"minimal"`, `"low"`, `"medium"`, `"high"`[^15][^14] |
| `search_mode` on Perplexity API | ✅ Confirmed | Values: `"web"`, `"academic"`, `"sec"`[^14] |
| Perplexity `citations` field shape | ✅ Confirmed | `array[string]` (URL strings); `search_results` has title/snippet[^14] |
| `ToolRuntime` / `InjectedStore` | ✅ Stable | Available in `langgraph.prebuilt` for store injection[^1] |
| `create_react_agent` (prebuilt) | ✅ Stable | Convenience wrapper over the ToolNode+tools_condition pattern[^2] |
| Legacy `AgentExecutor`, `LLMChain` | ❌ Deprecated | Do not use in new code |

---

## References

1. [tool_node | langgraph.prebuilt](https://reference.langchain.com/python/langgraph.prebuilt/tool_node)

2. [Call tools - GitHub Pages](https://langchain-ai.github.io/langgraph/how-tos/tool-calling/) - Build reliable, stateful AI systems, without giving up control

3. [Tool Calling in LangGraph - Auto Learning Agents](https://www.autolearningagents.com/langgraph/tool-calling.php) - How to implement tool calling in LangGraph agents, including defining tools, handling tool results, ...

4. [Building and Using Tools in LangChain | by Warishayat](https://medium.com/@warishayat/building-and-using-tools-in-langchain-ad1cb0e16922) - LangChain provides a flexible framework to extend the capabilities of LLMs (Large Language Models) b...

5. [LangChain Python API 文档](https://python-api.langchain.ac.cn/en/latest/tools/langchain_core.tools.StructuredTool.html)

6. [response_format | langchain_core - LangChain Reference Docs](https://reference.langchain.com/python/langchain-core/tools/base/BaseTool/response_format) - Python API reference for tools.base.BaseTool.response_format in langchain_core. Part of the LangChai...

7. [ToolNode and Tool Execution | langchain-ai/langgraph | DeepWiki](https://deepwiki.com/langchain-ai/langgraph/8.2-toolnode-and-tool-execution) - This page documents the `ToolNode` class and the tool execution system in LangGraph's prebuilt compo...

8. [prebuilt ToolNode and async def tools #1382 - GitHub](https://github.com/langchain-ai/langgraph/discussions/1382) - Hi, I have a query regarding the tool calling using the prebuilt ToolNode. I see that the tool execu...

9. [Source code for langchain_openai.tools.custom_tool](https://python.langchain.com/api_reference/_modules/langchain_openai/tools/custom_tool.html)

10. [Async @tool functions · Issue #8065 · langchain-ai/langchain](https://github.com/langchain-ai/langchain/issues/8065) - Feature request Support async functions with the @tool decorator (and StructuredTool.from_function, ...

11. [Binding Tools to Models — LangGraph Agents](https://www.braindrip.blog/courses/langgraph-agents/02-tools-and-models/binding-tools-to-models) - `model.bind_tools(tools)` attaches tool definitions to a chat model so the LLM can generate structur...

12. [ToolNode - LangGraph](https://langchain-ai-langgraph-40.mintlify.app/api/prebuilt/tool-node)

13. [tools_condition | langgraph.prebuilt](https://reference.langchain.com/python/langgraph.prebuilt/tool_node/tools_condition)

14. [Create Chat Completion - Perplexity API](https://docs.perplexity.ai/api-reference/sonar-post) - Generate a chat completion response for the given conversation.

15. [Sonar Deep Research — Async Mode and Reasoning Effort Now Live](https://community.perplexity.ai/t/sonar-deep-research-async-mode-and-reasoning-effort-now-live/4736) - Sonar deep research just got a big upgrade: Async mode is now live — submit long-running deep resear...

16. [perplexity-sonar-deep-research](https://ai.cloudprice.net/api/v1/models/perplexity-sonar-deep-research)

17. [LangSmith Observability - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/observability)

18. [Add metadata and tags to traces - Docs by LangChain](https://docs.langchain.com/langsmith/add-metadata-tags)

19. [Call a tool with both args_schema and InjectedState results in error · langchain-ai langgraph · Discussion #3405](https://github.com/langchain-ai/langgraph/discussions/3405) - Hi, I have two different classes in my Tool. One to control my State values and another to control t...

20. [LangGraph CLI treats InjectedState as required tool ...](https://forum.langchain.com/t/langgraph-cli-treats-injectedstate-as-required-tool-parameter-and-fails-the-validation/1761) - Context This error only occurs when running the graph via langgraph dev command. The same code works...

21. [Perplexity: Sonar Deep Research – API Quickstart | OpenRouter](https://openrouter.ai/perplexity/sonar-deep-research/api) - Sonar Deep Research is a research-focused model designed for multi-step retrieval, synthesis, and re...

