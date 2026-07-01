# Research Index

Reference notes for building a production LangGraph agent. Stack: **LangGraph v1.x + LangChain v1.x (`langchain-anthropic`) + LangSmith + FAISS + Perplexity Sonar API**, Python, current as of mid-2026.

---

## LangGraph Core & Agent Architecture

- **[Persistence, State Schema & Human-in-the-Loop Interrupts](langgraph-production-agent-persistence-state-schema-and-human-in-the-loop-interrupts.md)**
  Checkpointers (`InMemorySaver` / `SqliteSaver` / Postgres), `StateSnapshot` semantics, `interrupt()` + `Command(resume=...)`, and state-schema reducers for safe round-tripping of accumulated fields.

- **[Tool Best Practices: Definition, ToolNode & External API Wrapping](langgraph-tool-best-practices-definition-toolnode-and-external-api-wrapping-2026.md)**
  The `@tool` decorator and `StructuredTool`, correct import paths (`langchain_core.tools`), `ToolNode` wiring, and patterns for wrapping external APIs.

- **[Resilient Nodes: Retry, Timeout & Fixture Fallback](resilient-langgraph-nodes-retry-timeout-and-fixture-fallback-langgraph-1.2-python-async.md)**
  LangGraph 1.2 fault-tolerance primitives — `RetryPolicy`, `TimeoutPolicy`, and `error_handler` — and a submit-and-poll strategy for long-running Perplexity Deep Research calls with a `degraded` fallback flag.

- **[Critical Cautions, Anti-Patterns & Breaking Changes (2026)](langgraph-production-agent-critical-cautions-anti-patterns-and-breaking-changes-2026.md)**
  Priority-ranked (🔴→🔵) list of production footguns: node re-execution on resume, `@task` caching silently breaking under the API server, and other silent-corruption traps.

## Retrieval (FAISS)

- **[LangChain + FAISS Retrieval Layer: Score Thresholding & Index Versioning](langchain-faiss-retrieval-layer-score-thresholding-and-index-versioning-for-production-langgraph-agents.md)**
  Meaningful score thresholding (the L2-vs-cosine sign-inversion pitfall, the `similarity_score_threshold` double-filtering bug) and reproducible index build/versioning for stable evaluation.

## Observability & Evaluation (LangSmith)

- **[Tracing & Eval Enrichment for LangGraph Agents](langsmith-tracing-and-eval-enrichment-for-langgraph-agents.md)**
  Environment bootstrap, `langsmith.configure()` vs. `tracing_context`, and enriching traces with tags/metadata for LangGraph runs.

- **[Evaluation Design: LLM-as-Judge for Grounding/Hallucination Detection](langsmith-evaluation-design-llm-as-judge-for-grounding-hallucination-detection.md)**
  Building a labeled LangSmith dataset and per-example/summary evaluators to measure precision/recall/F1 of a judge that flags per-claim groundedness in spec convention checks.
