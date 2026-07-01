# LangGraph Production Agent: Persistence, State Schema, and Human-in-the-Loop Interrupts

> Stack: LangGraph + LangChain (langchain-anthropic) + LangSmith + FAISS · Python · Stable as of mid-2026

***

## Executive Summary

Three mechanisms work together to give a production LangGraph agent durable, resumable execution with human oversight:

1. **Checkpointers** persist a full `StateSnapshot` after every super-step, providing the substrate for fault-tolerance, human-in-the-loop, and time-travel.
2. **`interrupt()` + `Command(resume=...)`** pause and resume a node mid-graph; the runtime re-executes the node from its top on resume, so side effects placed before the `interrupt()` call must be idempotent.
3. **State schema + reducers** control whether a node update overwrites or accumulates a field; correctly declaring reducers is what lets the checkpointer round-trip complex accumulated fields without corruption.

***

## 1. Checkpointers

### What They Persist

A checkpointer writes a `StateSnapshot` at every **super-step boundary** — one tick of the graph where all nodes scheduled for that step finish. Snapshots include: all state channel values (with reducer-aware merging), `next` (nodes to execute next), step counter, and pending writes from any node that completed within a super-step before a failure.[^1]

This means a crash that kills the process mid-super-step still has per-task writes already durably stored; on the next `invoke()` with the same `thread_id`, the completed nodes are skipped and only the interrupted super-step re-executes.[^2][^1]

### The Three Built-in Options

| Checkpointer | Package | Durability | Crash-safe? | Use Case |
|---|---|---|---|---|
| `InMemorySaver` (also aliased `MemorySaver` in some imports) | `langgraph` (bundled) | RAM only | ❌ — lost on restart[^3] | Dev / unit tests |
| `SqliteSaver` / `AsyncSqliteSaver` | `langgraph-checkpoint-sqlite` (separate install) | SQLite file on disk | ✅ single-server | Local dev, take-home scale, single-process production[^4] |
| `PostgresSaver` / `AsyncPostgresSaver` | `langgraph-checkpoint-postgres` (separate install) | PostgreSQL, shared across replicas | ✅ full production | Multi-instance, horizontally scaled, LangSmith-grade production[^3][^1] |

> ⚠️ **Naming note (inferred, flag):** LangChain docs use both `MemorySaver` and `InMemorySaver` in different places. Current stable docs (2026) import `InMemorySaver` from `langgraph.checkpoint.memory`; some older examples still show `MemorySaver` from the same module. Both resolve to the same in-memory implementation. Always confirm with `from langgraph.checkpoint.memory import InMemorySaver`.[^1]

### Attaching a Checkpointer to a Compiled Graph

The checkpointer is passed once at **compile time**:[^1]

```python
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import StateGraph

builder = StateGraph(AgentState)
# ... add nodes and edges ...

checkpointer = PostgresSaver.from_conn_string("postgresql://user:pass@host:5432/db")
checkpointer.setup()   # creates tables — run once, not on every startup
graph = builder.compile(checkpointer=checkpointer)
```

Every subsequent `graph.invoke(input, config={"configurable": {"thread_id": "..."}})` call reads and writes through that checkpointer automatically.[^4][^1]

### PostgresSaver Setup Gotchas

- Call `.setup()` **exactly once** to create the four required tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).[^5][^6]
- When manually constructing a `psycopg.Connection` (rather than using `from_conn_string`), you **must** set `autocommit=True` and `row_factory=dict_row`; omitting either causes `TypeError` at runtime.[^7][^5]
- `thread_id` values longer than 255 characters will cause a database column overflow — use a UUID.[^3]
- For async graphs (`ainvoke` / `astream`), use `AsyncPostgresSaver` from `langgraph.checkpoint.postgres.aio`.[^6][^1]

### Durability Modes

Durability controls **when** checkpoints are flushed, independent of which backend you use:[^2][^1]

| Mode | When checkpoint is written | Crash guarantee | Performance |
|---|---|---|---|
| `"exit"` | Only at graph exit (success, error, or interrupt) | None mid-run | Fastest |
| `"async"` | Asynchronously while the next step executes | Small crash window possible | Good |
| `"sync"` | Synchronously before the next step starts | Every super-step is durable | +1 DB write per step |

```python
graph.stream(input, config=config, durability="sync")
```

For a human-approval flow with a long external call, use `"sync"` or `"async"` — `"exit"` gives no crash recovery between super-steps.[^2]

### Recommended Checkpointer for "Take-Home Scale, Production-Shaped"

**`SqliteSaver` for single-process deployment; `PostgresSaver` for anything requiring durability across restarts or horizontal scale.**

- For a take-home agent that is clearly single-process: `SqliteSaver` is the pragmatic choice — persistent, zero-ops, no external service dependency.
- The moment you add a second process replica, a Docker restart, or a LangSmith Agent Server deployment, switch to `PostgresSaver`. The Agent Server ignores any manually configured checkpointer and manages Postgres automatically via `POSTGRES_URI`.[^8]

***

## 2. `interrupt()` and `Command(resume=...)`: The Exact Pause/Resume Mechanism

### How It Works

`interrupt()` is a function imported from `langgraph.types`. When called inside a node, it raises a special `GraphInterrupt` exception that the runtime catches, saves the current graph state to the checkpointer, and surfaces the payload to the caller.[^9]

```python
from langgraph.types import interrupt

def human_approval_node(state: AgentState):
    decision = interrupt({
        "question": "Approve this action?",
        "payload": state["pending_action"],
    })
    # After resume: decision == whatever was passed to Command(resume=...)
    return {"approved": decision}
```

The interrupt payload arrives on the caller side via:
- `stream.interrupts` when using `graph.stream_events(..., version="v3")` — **recommended**
- `result["__interrupt__"]` when using `graph.invoke()`[^9]

Resuming injects the human's response back into the node:

```python
from langgraph.types import Command
graph.stream_events(Command(resume=True), config=config, version="v3").output
```

> ⚠️ **Critical: `interrupt()` implementation uses exceptions — never wrap it in a bare `try/except Exception`**. The interrupt works by throwing a special internal exception that propagates up to the runtime. A bare `except Exception` catches that exception and silently eats the interrupt. Use specific exception types (e.g., `except NetworkError`) if you need error handling around adjacent code.[^9]

### The Re-Execution Gotcha

**The node re-runs from its top on every resume.** LangGraph resumes not from the line after `interrupt()` but from the beginning of the node function. Resume values are matched to interrupts **by index** — the Nth `interrupt()` call in the node is matched to the Nth resume value in the task's resume list.[^10][^9]

This has two direct consequences:

1. **Side effects placed before `interrupt()` will fire again** on every resume. An `INSERT` before `interrupt()` creates duplicate rows; a non-idempotent API call fires twice.
2. **Do not change the order or conditionality of `interrupt()` calls** inside a node across code deployments while threads are mid-flight — index mismatch silently misroutes resume values.[^9]

### Safe Pattern: Idempotent-Before, Effects-After

```python
def approval_node(state: AgentState):
    # ✅ BEFORE interrupt: only idempotent operations
    db.upsert_record(
        id=state["record_id"], status="pending_approval"
    )  # upsert is safe to repeat

    # ✅ interrupt() as early as possible
    approved = interrupt({
        "question": "Approve the pending record?",
        "record": state["record_id"],
    })

    # ✅ AFTER interrupt: all side effects with consequences
    if approved:
        db.create_audit_log(action="approved", record_id=state["record_id"])
        external_api.post_approval(state["record_id"])

    return {"approved": approved}
```

The best structural option is to split into **two nodes**: a `prepare_node` (idempotent pre-work) and an `effects_node` (post-approval writes), with the `interrupt()` living in a clean `approval_node` between them.[^10][^9]

### Minimal CLI Loop Template (Safe Against Re-Execution)

```python
import uuid
from langgraph.types import Command

config = {"configurable": {"thread_id": str(uuid.uuid4())}}
stream_input = initial_payload   # plain dict for first run

while True:
    stream = graph.stream_events(stream_input, config=config, version="v3")

    # Drain the stream (token streaming, state snapshots, etc.)
    for msg in stream.messages:
        for token in msg.text:
            print(token, end="", flush=True)
    print()

    if not stream.interrupted:
        # Graph completed normally
        final = stream.output
        break

    # Surface all interrupt payloads to the human
    for intr in stream.interrupts:
        print(f"\n[INTERRUPT] {intr.value}")

    # Collect human response (approve / reject / edit)
    raw = input("Response (approve/reject/edit <json>): ").strip()
    if raw == "approve":
        resume_val = True
    elif raw == "reject":
        resume_val = False
    else:
        import json
        resume_val = json.loads(raw.removeprefix("edit "))

    stream_input = Command(resume=resume_val)
    # thread_id stays the same in config → resumes from the saved checkpoint
```

Key safety properties of this template:
- `thread_id` never changes between iterations, so the runtime always loads the correct checkpoint.[^9]
- `Command(resume=...)` is the **only** input variant for resuming; do not pass `Command(update=...)` to continue a conversation — use a plain dict for new turns.[^11]
- The loop handles multiple sequential interrupts without needing to know how many there are.

***

## 3. Checkpointing as the Durability Substrate for Long External Calls

The same checkpointer that enables `interrupt()` is what makes a multi-minute external call durable across crashes. The mechanism is identical: the graph saves state after each super-step, and `invoke()` with the same `thread_id` fast-forwards past completed nodes.[^1][^2]

For a long-running call (e.g., a 3-minute LLM batch request, an external webhook wait), the architectural implication is:

> **Place the long call and the `interrupt()` in separate nodes, or wrap the long call in a `@task`.**

If both the long call and the `interrupt()` are in the same node, a crash during the long call forces a node re-execution on resume — which re-fires the long call. If the long call is in its own preceding node, the checkpointer has already committed that node's output before the approval node even starts.[^12][^11]

Using `@task` from `langgraph.func` provides finer-grained durability: completed task results inside a node are checkpointed so that a node re-execution on resume skips already-finished tasks:[^11][^12]

```python
from langgraph.func import task
import requests

@task
def call_slow_api(url: str) -> str:
    """This result is checkpointed — won't re-run if node re-executes."""
    return requests.post(url, json={...}).json()["result"]

def research_node(state: AgentState):
    # @task result survives node re-execution on resume
    future = call_slow_api(state["api_url"])
    result = future.result()
    return {"research_result": result}
```

### Graph Topology for Durable Long Call + Approval

```
START → prepare_node → long_call_node (@task inside) → approval_node (interrupt()) → effects_node → END
```

This ensures: (1) the long call's result is checkpointed before the approval interrupt fires, (2) the approval node's re-execution on resume is cheap and idempotent (the interrupt value comes from the task resume list, and all pre-interrupt work is just an upsert), and (3) post-approval side effects live in `effects_node` and run exactly once.[^10][^2]

***

## 4. State Schema Mechanics

### TypedDict vs. Pydantic

| | `TypedDict` | Pydantic `BaseModel` |
|---|---|---|
| Performance | Faster (no validation overhead) | Slower — validated on every update[^13] |
| Validation | None at runtime | Full recursive field validation |
| Default values | Requires `dataclass` or `NotRequired` | Native |
| Reducer declaration | `Annotated[T, reducer]` | `Annotated[T, reducer]` (same syntax) |
| create_agent compat | ✅ | ❌ — `create_agent` factory does not support Pydantic state[^13] |
| Recommendation | Default for all agents | Use only when field validation catches real bugs |

### Reducers: When You Need `Annotated[..., reducer]`

Without a reducer, every node update **overwrites** the field with the value the node returns — last-write-wins within a super-step.[^11]

**One-line rule:**

> Add a reducer to any field that must *accumulate* across node invocations, or that two nodes in the same super-step might update simultaneously.

Concretely:

- `messages: list[AnyMessage]` — **needs** `Annotated[list[AnyMessage], add_messages]` so messages append rather than overwrite, and so message deduplication by ID works.[^11]
- `search_results: Annotated[list[str], operator.add]` — accumulates results from parallel tool calls.[^14][^11]
- `status: str` — plain last-write-wins, no reducer needed.
- `approved: bool` — plain last-write-wins, no reducer needed.

**Does a flat all-primitive state avoid reducers entirely?** Yes, with a significant caveat: if any two nodes run in the same super-step (i.e., in parallel via fan-out) and both write the same field, the update with no reducer raises `InvalidUpdateError`. A flat primitive state avoids reducers safely only in fully sequential graphs.[^10]

### Key Reducer Functions

| Reducer | Import | Effect |
|---|---|---|
| `operator.add` | `from operator import add` | Concatenates lists or sums numbers |
| `add_messages` | `from langgraph.graph.message import add_messages` | Appends new messages; deduplicates by message ID |
| Custom function | inline | Any `(existing, new) -> merged` function |
| `Overwrite(value=...)` | `from langgraph.types import Overwrite` | Bypasses a reducer and force-writes directly[^15] |

```python
from typing import Annotated
from typing_extensions import TypedDict
from operator import add
from langgraph.graph.message import add_messages
from langchain_core.messages import AnyMessage

class AgentState(TypedDict):
    # Reducer: append-on-update
    messages: Annotated[list[AnyMessage], add_messages]
    # Reducer: accumulate tool results across parallel branches
    search_results: Annotated[list[str], add]
    # No reducer: plain last-write-wins scalars
    approved: bool
    pending_action: str
    thread_id: str
```

### Pydantic State and Reducers

Pydantic state declares reducers identically via `Annotated`, but the model fields are validated on every update. A field typed `Annotated[list[str], operator.add]` in a Pydantic state will validate that the merged list contains only `str` after each node step. This adds safety at the cost of performance.[^13][^16]

> ⚠️ **Known flux (flag):** A GitHub issue filed April 2025 reported inconsistent reducer behavior for `Optional` and nullable fields in Pydantic state (LangGraph 0.3.30). If you use Pydantic state with nullable fields and reducers, test reducer behavior explicitly rather than relying on type annotations alone.[^16]

***

## 5. Version-Specific API Flags

### `interrupt()` API Across LangGraph Versions

- **Pre-1.0 / v0.1.x:** Interrupts were primarily done via `interrupt_before=[...]` / `interrupt_after=[...]` compile-time breakpoints — static, not dynamic. The dynamic `interrupt()` function did not exist as a first-class API.
- **v0.2.x:** `interrupt()` function added as a dynamic breakpoint; resume via `Command(resume=...)` introduced.[^17]
- **v0.3.x (JS reference):** Breaking — interrupts now propagate properly in `"values"` stream mode and `.invoke()`, surfaced under `__interrupts` key.[^18]
- **v0.4.x (current, ~1.x Python):** `Interrupt` interface cleaned up — `when` and `ns` fields removed in favor of `id` and `values`; `stream_events(..., version="v3")` is now the recommended streaming surface, exposing `stream.interrupts`, `stream.interrupted`, and `stream.output`.[^18][^9]

> ⚠️ **Inferred (flag):** The Python LangGraph version changelog is not directly indexed in the above sources; version numbering cross-referenced from LangGraph.js changelog and Python PyPI package history. Python LangGraph 0.5.x / 1.x behavior matches the interrupt semantics described in the current official docs cited throughout this report. Always pin `langgraph` and `langgraph-checkpoint-*` versions in `requirements.txt` — checkpointer table schemas changed between minor versions and old checkpoints may be incompatible.[^19][^18]

### `InMemorySaver` vs `MemorySaver` Naming

> ⚠️ **In flux (flag):** Some docs and community examples import `MemorySaver`; the current `langgraph.checkpoint.memory` module exports `InMemorySaver` as the canonical name. Both work in current stable releases (this is confirmed by the official docs using both names), but prefer `InMemorySaver` for new code to match the latest documentation convention.[^3][^1]

### `stream_events(..., version="v3")` vs `.invoke()` / `.stream()`

The v3 streaming API (`stream_events`) is the recommended production pattern for HITL because it exposes structured `stream.interrupts` tuples, token-level `stream.messages`, and the full final `stream.output` without requiring manual parsing of `__interrupt__` sentinel keys. Using `.invoke()` still works and is valid for non-streaming or test scenarios.[^9]

***

## 6. Complete Minimal Production Template

```python
import operator
import uuid
from typing import Annotated
from typing_extensions import TypedDict

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AnyMessage
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.func import task
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt


# ── State Schema ──────────────────────────────────────────────────────────────
class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]   # accumulate, dedup by ID
    search_results: Annotated[list[str], operator.add]     # accumulate across branches
    pending_action: str      # last-write-wins primitive — no reducer needed
    approved: bool           # last-write-wins primitive — no reducer needed


# ── Durable external call (checkpointed — won't re-run on node re-execution) ──
@task
def call_external_api(query: str) -> str:
    import requests
    return requests.post("https://api.example.com/query", json={"q": query}).text


# ── Nodes ─────────────────────────────────────────────────────────────────────
model = ChatAnthropic(model="claude-opus-4-5")

def agent_node(state: AgentState):
    response = model.invoke(state["messages"])
    return {
        "messages": [response],
        "pending_action": response.content,
    }

def research_node(state: AgentState):
    # @task result is checkpointed; safe if node re-runs due to crash or interrupt
    future = call_external_api(state["pending_action"])
    return {"search_results": [future.result()]}

def human_approval_node(state: AgentState):
    # ✅ Only idempotent ops before interrupt()
    # (upsert, set-status, etc. — nothing that creates a new row each call)

    # ✅ interrupt() as early as meaningful
    approved = interrupt({
        "question": "Approve this action?",
        "action": state["pending_action"],
        "research": state["search_results"],
    })
    return {"approved": approved}

def execute_node(state: AgentState):
    # ✅ All irreversible side effects live here — runs exactly once
    if state["approved"]:
        print(f"Executing: {state['pending_action']}")
        # ... actual execution ...
    return {}


# ── Graph ─────────────────────────────────────────────────────────────────────
builder = StateGraph(AgentState)
builder.add_node("agent", agent_node)
builder.add_node("research", research_node)
builder.add_node("approval", human_approval_node)
builder.add_node("execute", execute_node)

builder.add_edge(START, "agent")
builder.add_edge("agent", "research")
builder.add_edge("research", "approval")
builder.add_edge("approval", "execute")
builder.add_edge("execute", END)

# ── Checkpointer (production: Postgres; dev: swap for SqliteSaver) ─────────────
DB_URI = "postgresql://user:pass@localhost:5432/agent_db"
with PostgresSaver.from_conn_string(DB_URI) as checkpointer:
    checkpointer.setup()  # idempotent — safe to call on startup
    graph = builder.compile(checkpointer=checkpointer)

    # ── CLI Loop ──────────────────────────────────────────────────────────────
    config = {"configurable": {"thread_id": str(uuid.uuid4())}}
    stream_input = {"messages": [{"role": "user", "content": "Draft a contract."}],
                    "search_results": [], "pending_action": "", "approved": False}

    while True:
        stream = graph.stream_events(stream_input, config=config,
                                     version="v3", durability="sync")
        for msg in stream.messages:
            for token in msg.text:
                print(token, end="", flush=True)
        print()

        if not stream.interrupted:
            print("Done:", stream.output)
            break

        for intr in stream.interrupts:
            print(f"\n[REQUIRES APPROVAL]\n{intr.value}")

        raw = input("approve / reject / edit <json>: ").strip()
        if raw == "approve":
            resume_val = True
        elif raw == "reject":
            resume_val = False
        else:
            import json
            resume_val = json.loads(raw.removeprefix("edit "))

        stream_input = Command(resume=resume_val)
```

***

## 7. Quick Reference: Decision Rules

| Question | Answer |
|---|---|
| Dev/unit test checkpointer | `InMemorySaver` — zero setup, zero deps |
| Single-server production | `SqliteSaver` — file-backed, persistent, no infra |
| Multi-replica or LangSmith Server | `PostgresSaver` — shared, durable, auto-managed by Agent Server[^8] |
| Durability mode for HITL + long call | `"sync"` (guaranteed per-step) or `"async"` (good perf, tiny crash window)[^2] |
| Does a field need a reducer? | Yes if it accumulates across calls OR two parallel nodes both write it[^11][^10] |
| Can flat all-primitive state skip reducers? | Yes, in sequential graphs only — parallel branches need reducers on shared fields[^10] |
| Where to put irreversible side effects? | After `interrupt()`, ideally in a separate downstream node[^9][^10] |
| What to wrap with `@task`? | Any long external call where re-execution on resume would be wasteful or harmful[^11][^12] |

---

## References

1. [checkpoints | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/checkpoints) - Checkpoints allow LangGraph agents to persist their state within and across multiple interactions. A...

2. [Durable Execution - AI Engineer Path - Khader Zatari](https://khaderz.com/en/ai-engineer-path/langgraph/durable-execution) - AI Engineer at Wix. I build AI systems and teach what I learn — for engineers and for everyone else.

3. [Persistence - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/persistence) - LangGraph provides two complementary persistence systems: Checkpointers persist a thread's graph sta...

4. [BE THE CODER > Agentic AI > Building stateful multi-agent apps ...](http://bethecoder.com/applications/tutorials/agentic-ai/langgraph/langgraph-persistence-with-checkpointers.html) - Simple, Easy to understand and quality tutorial on Agentic AI, Using LangGraph checkpointers to pers...

5. [langgraph-checkpoint-postgres](https://pypi.org/project/langgraph-checkpoint-postgres/) - Library with a Postgres implementation of LangGraph checkpoint saver.

6. [LangGraph使用PostgreSaver持久化，初始化与异步实现的一些细节](https://blog.csdn.net/baobaodarenya/article/details/151855700) - 文章浏览阅读493次，点赞14次，收藏12次。langgraph.checkpoint.postgres初始化时默认在public schema下创建四张表。如果使用图流程的异步输出，需要搭配使用As...

7. [DOC: Langgraph checkpoint postgres setup is incomplete · Issue #4937 · langchain-ai/langgraph](https://github.com/langchain-ai/langgraph/issues/4937) - Issue with current documentation: I have recently started using the langgraph postgres checkpointer....

8. [Issue with Checkpoint Persistence in LangGraph Docker ...](https://github.com/langchain-ai/langgraph/discussions/4375) - Hi, I'm currently building a LangGraph container using the CLI. Everything works well alongside Redi...

9. [interrupt | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/types/interrupt)

10. [VII. FAQs & "Gotchas" · LangGraph Cheatsheet](https://sumanmichael.github.io/langgraph-cheatsheet/cheatsheet/faqs-gotchas/) - A comprehensive cheatsheet and practical guide for building applications with LangGraph.

11. [Graph API overview - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/graph-api) - In this example, we've used the Annotated type to specify a reducer function ( operator.add ) for th...

12. [LangGraph Durable Execution - H-A - Hangbok Archive](https://hangbok-archive.com/ai/langgraph/langgraph-durable-execution/) - LangGraph 의 진행 상황을 저장해서 중단된 지점부터 정확히 재개할 수 있는 실행 방식. CheckPointer에 대한 기본적인 사용 방법.

13. [Use the graph API - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/use-graph-api) - How to use reducers to control how state updates are processed. ​. Define state. State in LangGraph ...

14. [Building Stateful Agents with LangGraph's Annotated - Medium](https://medium.com/@mrcoffeeai/building-stateful-agents-with-langgraphs-annotated-559608c46d7e) - Building complex AI agents often requires more than a simple chain of thoughts; it requires a statef...

15. [Overwrite | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/types/Overwrite) - Overwrite. Bypass a reducer and write the wrapped value directly to a BinaryOperatorAggregate channe...

16. [Inconsistent reducer behavior for Optional, nullable and regular data ...](https://github.com/langchain-ai/langgraph/issues/4305) - LangGraph ver 0.3.30 Observed inconsistent reducer behavior on types with different annotations. pyd...

17. [LangGraph v0.2: Increased customization with new ...](https://www.blog.langchain.com/langgraph-v0-2/) - LangGraph v0.2 includes new checkpointer libraries for increased customization — including a SQLite ...

18. [LangGraph Over Time - GitHub Pages](https://langchain-ai.github.io/langgraphjs/versions/) - Build language agents as graphs

19. [langgraph-checkpoint-postgres issue with version update #3557](https://github.com/langchain-ai/langgraph/issues/3557) - Checked other resources This is a bug, not a usage question. For questions, please use GitHub Discus...

