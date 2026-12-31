# Architecture Decision Log (Interview Prep)

This document captures the key engineering trade-offs behind **Project 1A: Autonomous Financial Research Agent (AFRA)** to support technical review and the Zetheta AI Interview.

## ADR-001: Custom Plan-and-Execute + ReAct State Machine vs. Black-Box Framework
- **Decision:** Implemented an explicit Python state machine in [`agent/orchestrator.py`](agent/orchestrator.py) (`PLAN -> THINK -> ACT -> OBSERVE -> REFLECT -> SYNTHESIZE -> COMPLETE`).
- **Why:** Frameworks like opaque multi-agent wrappers hide prompt loops, retry paths, and duplicate calls. Our explicit state machine guarantees deterministic loop detection (`sha256(tool, args)`), max-iteration bounds, Pydantic-validated tool envelopes, and live SSE streaming of every reasoning step.
- **Trade-off:** Slightly more orchestration boilerplate (~300 lines), repaid by full auditability and reproducible benchmark runs.

## ADR-002: Hybrid LLM + Deterministic Rule Planner/Synthesizer
- **Decision:** `agent/llm_client.py` supports Gemini, OpenAI, and Anthropic over raw `httpx` REST calls, and transparently falls back to a deterministic financial analyst planner when no API key is configured.
- **Why:** Eliminates heavy SDK lock-in, prevents runtime crashes when keys are absent or rate-limited, and ensures zero hallucinated numbers. The active mode (`gemini` / `openai` / `anthropic` / `deterministic`) is recorded in every run result and trace.
- **Trade-off:** Deterministic executive prose is more templated than frontier LLM phrasing, though all quantitative claims and citations remain strictly identical to source data.

## ADR-003: Standardized `ToolEnvelope` & Graceful Real-Snapshot Fallbacks
- **Decision:** Every tool in `tools/` returns `{ tool_name, data, source, source_url, timestamp_utc, confidence, fallback_used, fallback_reason, latency_ms, errors }`.
- **Why:** Enables uniform observability, automatic SQLite telemetry logging, and safe fallback recovery to previously captured **real** API snapshots (never fake placeholder numbers) when live endpoints timeout or return HTTP 429.
- **Trade-off:** A cold environment without prior cache cannot fall back on the very first timeout of an endpoint like `market_quote_tool`, so news falls back dynamically to `web_search_tool` / Google News RSS.

## ADR-004: Source Authority Hierarchy & >2% Conflict Threshold
- **Decision:** Cross-source metric checks in `synthesis/engine.py` enforce `SEC EDGAR (1) > Official Earnings Transcript (2) > Financial API (3) > News/Web (4)` and flag discrepancies exceeding `2.0%`.
- **Why:** Annual audited 10-K figures legitimately differ from trailing-twelve-month (`yfinance`) figures; surfacing the delta explicitly rather than silently averaging prevents analytical errors and builds institutional trust.
- **Trade-off:** TTM vs. FY differences can generate informative warnings on fast-growing companies (e.g., NVDA), so rationales explicitly note the FY-vs-TTM context.

## ADR-005: Zero-Download Deterministic Embeddings for ChromaDB
- **Decision:** `memory/long_term.py` registers a custom 384-dim L2-normalized hashing vectorizer (`DeterministicSemanticEmbedding`) over token unigrams and bigrams in persistent ChromaDB.
- **Why:** Avoids brittle 80MB+ ONNX weight downloads on CI/fresh machines while preserving real cosine similarity search, metadata filtering (`ticker`, `doc_type`, `date`), and full ChromaDB persistence.
- **Trade-off:** Lexical/n-gram similarity misses deep synonym paraphrases compared to dense transformer embeddings, so upgrading to `text-embedding-3-small` or `text-embedding-004` is an isolated one-class swap.

## ADR-006: Duochromatic Minimalist UI (`#E5E8E2` / `#789575` / `#303B3B`)
- **Decision:** Replaced dark neon dashboards with Pale Sage Ivory canvas (`#E5E8E2`), Muted Forest Sage accent (`#789575`), Deep Charcoal text (`#303B3B`), and sparing Burnt Amber (`#C8792C`) solely for conflict/risk alerts.
- **Why:** Matches equity research memo ergonomics, maximizes contrast and readability on both laptop and mobile viewports, and reserves color signal strictly for actionable anomalies.
