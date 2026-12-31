"""Custom Plan-and-Execute + ReAct orchestrator with structured JSON traces and streaming."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from agent.config import Settings, get_settings
from agent.llm_client import LLMClient
from agent.schemas import (
    AgentPhase,
    AgentRunResult,
    PlanStep,
    ResearchRequest,
    ToolEnvelope,
    TraceEvent,
    utc_now_iso,
)
from agent.tool_registry import ToolRegistry

logger = logging.getLogger("afra.orchestrator")

TraceCallback = Callable[[TraceEvent], Awaitable[None] | None]

SECTOR_PEER_MAP: dict[str, list[str]] = {
    "AAPL": ["MSFT", "GOOGL", "DELL"],
    "MSFT": ["AAPL", "GOOGL", "AMZN"],
    "NVDA": ["AMD", "INTC", "AVGO"],
    "AMD": ["NVDA", "INTC", "QCOM"],
    "AVGO": ["NVDA", "AMD", "QCOM"],
    "INTC": ["AMD", "NVDA", "TXN"],
    "GOOGL": ["META", "MSFT", "AMZN"],
    "META": ["GOOGL", "SNAP", "PINS"],
    "AMZN": ["MSFT", "WMT", "GOOGL"],
    "TSLA": ["F", "GM", "RIVN"],
    "JPM": ["BAC", "GS", "MS"],
    "JNJ": ["PFE", "UNH", "ABBV"],
    "TCS.NS": ["INFY.NS", "WIPRO.NS", "HCLTECH.NS"],
    "RELIANCE.NS": ["ONGC.NS", "IOC.NS", "TCS.NS"],
}

COMMON_TICKER_STOPWORDS = {
    "A", "I", "AM", "PM", "VS", "AI", "PE", "PB", "EV", "ROE", "ROA", "EPS", "FCF",
    "DCF", "SEC", "CEO", "CFO", "ETF", "GDP", "CPI", "YOY", "QOQ", "FY", "Q1", "Q2",
    "Q3", "Q4", "US", "UK", "EU", "IN", "ON", "AT", "TO", "OF", "BY", "OR", "AND",
    "THE", "FOR", "WITH", "FROM", "THIS", "THAT", "RISK", "BULL", "BEAR", "BASE",
    "MEMO", "FULL", "DATA", "NEWS", "API", "SMA", "RSI", "EBITDA", "GAAP", "NYSE",
    "NASDAQ", "HTTP", "HTML", "JSON", "PDF", "MD", "USD", "INR", "EUR",
}


class FinancialResearchAgent:
    """Autonomous financial research agent implementing PLAN -> THINK -> ACT -> OBSERVE -> REFLECT -> SYNTHESIZE."""

    def __init__(
        self,
        registry: ToolRegistry,
        memory: Any | None = None,
        synthesis_engine: Any | None = None,
        report_generator: Any | None = None,
        evaluator: Any | None = None,
        settings: Settings | None = None,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.registry = registry
        self.memory = memory
        self.synthesis_engine = synthesis_engine
        self.report_generator = report_generator
        self.evaluator = evaluator
        self.settings = settings or get_settings()
        self.llm = llm_client or LLMClient(self.settings)

    async def run(
        self,
        request: ResearchRequest,
        on_trace: TraceCallback | None = None,
    ) -> AgentRunResult:
        """Execute a full autonomous research workflow with auditable traces."""
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        started_at = utc_now_iso()
        start_clock = time.perf_counter()
        max_iterations = request.max_iterations or self.settings.agent_max_iterations

        trace: list[TraceEvent] = []
        seq = 0

        async def emit(
            phase: AgentPhase,
            summary: str,
            *,
            thought: str | None = None,
            tool_name: str | None = None,
            tool_args: dict[str, Any] | None = None,
            observation_preview: dict[str, Any] | None = None,
            confidence: float | None = None,
            latency_ms: float | None = None,
            error: str | None = None,
            metadata: dict[str, Any] | None = None,
        ) -> TraceEvent:
            nonlocal seq
            seq += 1
            ev = TraceEvent(
                run_id=run_id,
                seq=seq,
                phase=phase,
                summary=summary,
                thought=thought,
                tool_name=tool_name,
                tool_args=tool_args,
                observation_preview=observation_preview,
                confidence=confidence,
                latency_ms=latency_ms,
                error=error,
                metadata=metadata or {},
            )
            trace.append(ev)
            if self.memory is not None and hasattr(self.memory, "short_term"):
                self.memory.short_term.add_trace(run_id, ev.model_dump())
            if on_trace is not None:
                res = on_trace(ev)
                if asyncio.iscoroutine(res):
                    await res
            return ev

        # Resolve target tickers from request or query text
        tickers = _resolve_tickers(request.query, request.tickers)
        primary_ticker = tickers[0]
        peer_tickers = _resolve_peers(primary_ticker, tickers, request.peer_tickers)

        self.registry.reset_history()
        if self.memory is not None:
            self.memory.start_session(run_id, request.query, tickers)

        # Check episodic & long-term memory BEFORE making redundant downloads
        prior_episodes: list[dict[str, Any]] = []
        cached_sec_chunks: list[dict[str, Any]] = []
        memory_hit = False
        if self.memory is not None:
            prior_episodes = self.memory.episodic.get_ticker_history(primary_ticker, limit=3)
            cached_sec_chunks = self.memory.long_term.query(
                f"{primary_ticker} 10-K revenue risk factors MD&A",
                ticker=primary_ticker,
                top_k=4,
            )
            memory_hit = bool(prior_episodes or cached_sec_chunks)
            await emit(
                AgentPhase.THINK,
                f"Checked 3-layer memory for {primary_ticker}",
                thought=(
                    f"Found {len(prior_episodes)} prior episodic run(s) and "
                    f"{len(cached_sec_chunks)} cached vector chunk(s) in ChromaDB."
                ),
                metadata={
                    "prior_episodes": len(prior_episodes),
                    "cached_vector_chunks": len(cached_sec_chunks),
                    "memory_hit": memory_hit,
                },
            )

        # PHASE 1: PLAN
        planner_mode = self.llm.provider
        plan = await self._build_plan(
            request=request,
            tickers=tickers,
            peer_tickers=peer_tickers,
            has_cached_sec=bool(cached_sec_chunks),
            planner_mode=planner_mode,
        )
        await emit(
            AgentPhase.PLAN,
            f"Formulated {len(plan)}-step research plan for {', '.join(tickers)} ({planner_mode} planner)",
            thought=f"Objective: {request.query}. Peers: {', '.join(peer_tickers) or 'auto'}.",
            metadata={
                "planner_mode": planner_mode,
                "tickers": tickers,
                "peer_tickers": peer_tickers,
                "plan_steps": [p.model_dump() for p in plan],
                "available_tools_count": len(self.registry.names()),
            },
        )

        # PHASE 2: ReAct Execution Loop (THINK -> ACT -> OBSERVE -> REFLECT)
        tool_results: list[ToolEnvelope] = []
        seen_signatures: set[str] = set()
        redundant_calls = 0
        iterations = 0
        reflection_corrections = 0
        simulated_timeout_set = set(request.simulate_timeout_tools)
        pending_queue = list(plan)

        while pending_queue and iterations < max_iterations:
            step = pending_queue.pop(0)
            iterations += 1
            step.status = "in_progress"

            sig = _call_signature(step.tool_name, step.tool_args)
            if sig in seen_signatures:
                redundant_calls += 1
                step.status = "skipped"
                await emit(
                    AgentPhase.REFLECT,
                    f"Loop guard skipped duplicate call: {step.tool_name}",
                    thought="Exact (tool_name, tool_args) signature already executed in this session.",
                    tool_name=step.tool_name,
                    metadata={"loop_guard_triggered": True},
                )
                continue
            seen_signatures.add(sig)

            # THINK
            await emit(
                AgentPhase.THINK,
                f"Step {step.step_id}: {step.objective}",
                thought=step.rationale,
                tool_name=step.tool_name,
                tool_args=step.tool_args,
            )

            # ACT
            await emit(
                AgentPhase.ACT,
                f"Invoking {step.tool_name}",
                tool_name=step.tool_name,
                tool_args=step.tool_args,
            )

            env = await self.registry.execute(
                step.tool_name,
                step.tool_args,
                simulate_timeout=(step.tool_name in simulated_timeout_set),
            )

            # Fallback recovery if simulated timeout or primary tool failed
            if (not env.data or env.confidence == 0) and step.tool_name in simulated_timeout_set:
                env = await self._recover_from_failure(step, env)
                reflection_corrections += 1

            tool_results.append(env)
            preview = _summarize_observation(env)

            # Store in short-term + long-term memory
            if self.memory is not None:
                self.memory.record_tool_observation(
                    run_id=run_id,
                    ticker=str(step.tool_args.get("ticker", primary_ticker)),
                    envelope=env,
                )

            # OBSERVE
            is_ok = bool(env.data) and env.confidence > 0
            step.status = "done" if is_ok else "failed"
            await emit(
                AgentPhase.OBSERVE,
                f"{step.tool_name} {'succeeded' if is_ok else 'failed'} ({env.source}, {env.latency_ms:.0f}ms)",
                tool_name=step.tool_name,
                observation_preview=preview,
                confidence=env.confidence,
                latency_ms=env.latency_ms,
                error="; ".join(env.errors) if env.errors else None,
                metadata={
                    "source": env.source,
                    "fallback_used": env.fallback_used,
                    "timestamp_utc": env.timestamp_utc,
                },
            )

            # REFLECT: retry/adapt if a critical tool failed or sparse data found
            if not is_ok and step.retries < 1 and step.tool_name in {
                "market_quote_tool",
                "financial_news_tool",
            }:
                step.retries += 1
                reflection_corrections += 1
                if step.tool_name == "financial_news_tool":
                    fallback_step = PlanStep(
                        step_id=len(plan) + 1,
                        objective=f"Web search fallback for {primary_ticker} recent catalysts",
                        tool_name="web_search_tool",
                        tool_args={"query": f"{primary_ticker} latest earnings news financial analysis"},
                        rationale="News feed returned empty; escalating to web search fallback.",
                    )
                    fsig = _call_signature(fallback_step.tool_name, fallback_step.tool_args)
                    if fsig not in seen_signatures:
                        plan.append(fallback_step)
                        pending_queue.insert(0, fallback_step)
                        await emit(
                            AgentPhase.REFLECT,
                            f"Scheduled fallback search after {step.tool_name} failure",
                            thought="Self-reflection detected missing news context and inserted web_search_tool.",
                            metadata={"reflection_correction": True},
                        )

        if pending_queue and iterations >= max_iterations:
            await emit(
                AgentPhase.REFLECT,
                f"Max-iteration guard reached ({max_iterations}); proceeding to synthesis.",
                thought=f"{len(pending_queue)} step(s) deferred to bound runtime and prevent runaway loops.",
                metadata={"max_iteration_guard": True},
            )

        # PHASE 3: SYNTHESIZE + CONFLICT RESOLUTION
        await emit(
            AgentPhase.SYNTHESIZE,
            "Cross-checking multi-source metrics and applying Source Authority Hierarchy",
            thought=(
                f"Threshold for Data Conflict flag: >{self.settings.agent_conflict_threshold_pct:.1f}% delta "
                "(SEC EDGAR > Official Transcript > Financial API > News/Web)."
            ),
        )

        conflicts: list[Any] = []
        citations: list[Any] = []
        synthesis_data: dict[str, Any] = {}
        if self.synthesis_engine is not None:
            synthesis_output = await self.synthesis_engine.synthesize(
                query=request.query,
                tickers=tickers,
                peer_tickers=peer_tickers,
                tool_results=tool_results,
                prior_episodes=prior_episodes,
                cached_sec_chunks=cached_sec_chunks,
                simulate_conflict=request.simulate_conflict,
                as_of_utc=request.as_of_utc,
            )
            conflicts = synthesis_output["conflicts"]
            citations = synthesis_output["citations"]
            synthesis_data = synthesis_output["synthesis"]
        else:
            synthesis_data = {"summary": f"Collected {len(tool_results)} tool outputs for {tickers}."}

        # Report generation (Markdown + JSON)
        report_markdown = ""
        report_json: dict[str, Any] = {}
        if self.report_generator is not None:
            report_bundle = self.report_generator.generate(
                run_id=run_id,
                query=request.query,
                tickers=tickers,
                peer_tickers=peer_tickers,
                tool_results=tool_results,
                synthesis=synthesis_data,
                conflicts=conflicts,
                citations=citations,
                trace=trace,
                planner_mode=planner_mode,
            )
            report_markdown = report_bundle["markdown"]
            report_json = report_bundle["json"]

        completed_at = utc_now_iso()
        total_latency_ms = round((time.perf_counter() - start_clock) * 1000, 2)

        memory_stats: dict[str, Any] = {}
        if self.memory is not None:
            memory_stats = self.memory.get_session_stats(run_id, primary_ticker)
            memory_stats["memory_hit"] = memory_hit
            memory_stats["prior_episodes_count"] = len(prior_episodes)
            memory_stats["cached_chunks_used"] = len(cached_sec_chunks)

        # Build partial result for evaluator
        result = AgentRunResult(
            run_id=run_id,
            query=request.query,
            tickers=tickers,
            challenge_id=request.challenge_id,
            planner_mode=planner_mode,  # type: ignore[arg-type]
            started_at_utc=started_at,
            completed_at_utc=completed_at,
            total_latency_ms=total_latency_ms,
            iterations=iterations,
            plan=plan,
            trace=trace,
            tool_results=tool_results,
            conflicts=conflicts,
            citations=citations,
            synthesis=synthesis_data,
            report_markdown=report_markdown,
            report_json=report_json,
            memory_stats=memory_stats,
            status="completed" if any(r.data for r in tool_results) else "partial",
        )

        # Evaluation scorecard (20+ metrics)
        if self.evaluator is not None:
            scorecard = self.evaluator.evaluate(
                result=result,
                redundant_calls=redundant_calls,
                reflection_corrections=reflection_corrections,
            )
            result.eval_scorecard = scorecard

        # Persist episode + long-term report snapshot
        if self.memory is not None:
            self.memory.finalize_run(result)
            result.memory_stats = self.memory.get_session_stats(run_id, primary_ticker)
            result.memory_stats["memory_hit"] = memory_hit
            result.memory_stats["prior_episodes_count"] = len(prior_episodes)
            result.memory_stats["cached_chunks_used"] = len(cached_sec_chunks)

        # Append COMPLETE event to trace before finalizing returned snapshot
        await emit(
            AgentPhase.COMPLETE,
            f"Run complete for {', '.join(tickers)} in {total_latency_ms / 1000:.2f}s",
            confidence=0.9 if result.status == "completed" else 0.5,
            latency_ms=total_latency_ms,
            metadata={
                "conflicts_found": len(conflicts),
                "citations_count": len(citations),
                "eval_score": result.eval_scorecard.get("overall_score"),
            },
        )
        result.trace = list(trace)
        return result

    async def _recover_from_failure(
        self,
        step: PlanStep,
        failed_env: ToolEnvelope,
    ) -> ToolEnvelope:
        """Attempt real fallback snapshot recovery from SQLite cache or alternate live tool."""
        ticker = str(step.tool_args.get("ticker", "")).upper()
        if self.memory is not None and ticker:
            cached = self.memory.episodic.get_cached_response(step.tool_name, ticker)
            if cached and cached.get("data"):
                return ToolEnvelope(
                    tool_name=step.tool_name,
                    data=cached["data"],
                    source=f"sqlite_cache_fallback({cached['source']})",
                    source_url=cached.get("source_url"),
                    timestamp_utc=cached["timestamp_utc"],
                    confidence=max(0.45, round(float(cached.get("confidence", 0.75)) * 0.85, 2)),
                    fallback_used=True,
                    fallback_reason=f"Recovered real snapshot after error: {'; '.join(failed_env.errors)}",
                    latency_ms=failed_env.latency_ms,
                    errors=failed_env.errors,
                )

        # Secondary real fallback for financial news -> web search
        if step.tool_name == "financial_news_tool" and self.registry.has("web_search_tool"):
            alt = await self.registry.execute(
                "web_search_tool",
                {"query": f"{ticker} financial news earnings"},
            )
            if alt.data:
                alt.fallback_used = True
                alt.fallback_reason = f"Alternate tool fallback after {step.tool_name} timeout"
                alt.errors = failed_env.errors + alt.errors
                return alt

        return failed_env

    async def _build_plan(
        self,
        *,
        request: ResearchRequest,
        tickers: list[str],
        peer_tickers: list[str],
        has_cached_sec: bool,
        planner_mode: str,
    ) -> list[PlanStep]:
        """Use LLM planner if configured; otherwise deterministic domain-aware analyst plan."""
        if planner_mode != "deterministic":
            schemas = self.registry.export_llm_schemas()
            sys_prompt = (
                "You are a Principal Financial Research Agent planner. Return JSON with key 'steps': "
                "a list of {objective, tool_name, tool_args, rationale}. Use only registered tools. "
                "Order steps logically: market data & SEC filings -> statements & ratios -> "
                "earnings/news/macro -> peers & technicals."
            )
            usr_prompt = json.dumps(
                {
                    "query": request.query,
                    "tickers": tickers,
                    "peer_tickers": peer_tickers,
                    "has_cached_sec_chunks": has_cached_sec,
                    "include_transcript": bool(request.include_transcript_text),
                    "available_tools": [
                        {"name": s["name"], "description": s["description"], "parameters": s["parameters"]}
                        for s in schemas
                    ],
                },
                indent=2,
            )
            planned = await self.llm.complete_json(system_prompt=sys_prompt, user_prompt=usr_prompt)
            if planned and isinstance(planned.get("steps"), list):
                steps: list[PlanStep] = []
                for idx, item in enumerate(planned["steps"], start=1):
                    tname = item.get("tool_name", "")
                    if self.registry.has(tname):
                        steps.append(
                            PlanStep(
                                step_id=idx,
                                objective=str(item.get("objective", f"Run {tname}")),
                                tool_name=tname,
                                tool_args=item.get("tool_args", {}) if isinstance(item.get("tool_args"), dict) else {},
                                rationale=str(item.get("rationale", "LLM-selected research step")),
                            )
                        )
                if len(steps) >= 5:
                    return steps

        # Deterministic Junior Financial Analyst workflow using ALL relevant real tools
        primary = tickers[0]
        raw_steps: list[tuple[str, str, dict[str, Any], str]] = [
            (
                f"Fetch live market snapshot for {primary}",
                "market_quote_tool",
                {"ticker": primary},
                "Establish baseline price, market cap, 52-week range, beta, and sector classification.",
            ),
            (
                f"Search SEC EDGAR filings for {primary}",
                "sec_edgar_search",
                {"ticker": primary},
                "Locate CIK and latest 10-K/10-Q/8-K filings from the highest-authority primary source.",
            ),
            (
                f"Extract authoritative SEC XBRL financials and filing sections for {primary}",
                "sec_filing_extractor",
                {"ticker": primary, "prefer_cache": has_cached_sec},
                "Cross-verify Revenue, Net Income, EPS, Debt, and Item 1A/7 context against API figures.",
            ),
            (
                f"Pull multi-year financial statements for {primary}",
                "financial_statements_tool",
                {"ticker": primary},
                "Collect income statement, balance sheet, and cash flow trends from yfinance.",
            ),
            (
                f"Compute valuation and profitability ratios for {primary}",
                "valuation_ratios_tool",
                {"ticker": primary},
                "Assess P/E, EV/EBITDA, P/B, ROE, margins, and leverage profile.",
            ),
            (
                f"Retrieve technical indicators and price history for {primary}",
                "technical_summary_tool",
                {"ticker": primary, "period": "1y"},
                "Evaluate SMA 50/200, RSI-14, volatility, drawdown, and chart series.",
            ),
            (
                f"Gather recent financial news for {primary}",
                "financial_news_tool",
                {"ticker": primary, "max_items": 8},
                "Capture material catalysts, sentiment shifts, and UTC-timestamped risk events.",
            ),
            (
                f"Analyze earnings call commentary & guidance for {primary}",
                "earnings_transcript_tool",
                {
                    "ticker": primary,
                    "transcript_text": request.include_transcript_text or "",
                },
                "Extract management guidance, tone, and strategic priorities.",
            ),
            (
                f"Benchmark {primary} against industry peers ({', '.join(peer_tickers)})",
                "peer_comparison_tool",
                {"ticker": primary, "peers": peer_tickers},
                "Build peer valuation and profitability matrix for relative positioning.",
            ),
            (
                f"Evaluate macro & sector ETF context for {primary}",
                "macro_context_tool",
                {"ticker": primary},
                "Compare stock returns against S&P 500, NASDAQ, VIX, 10Y yield, and sector ETF.",
            ),
            (
                f"Run live web search for competitive & macro catalysts on {primary}",
                "web_search_tool",
                {"query": f"{primary} stock outlook analyst thesis risks 2025 2026"},
                "Supplement structured data with broader macro, regulatory, and competitor commentary.",
            ),
        ]

        # For multi-ticker comparison queries (e.g., GOOGL vs META), also pull core stats on secondary tickers
        for extra in tickers[1:3]:
            raw_steps.extend(
                [
                    (
                        f"Fetch market snapshot for comparison ticker {extra}",
                        "market_quote_tool",
                        {"ticker": extra},
                        f"Enable direct head-to-head comparison between {primary} and {extra}.",
                    ),
                    (
                        f"Compute valuation ratios for comparison ticker {extra}",
                        "valuation_ratios_tool",
                        {"ticker": extra},
                        f"Compare multiples, ROE, and margins directly against {primary}.",
                    ),
                    (
                        f"Extract SEC EDGAR financials for comparison ticker {extra}",
                        "sec_filing_extractor",
                        {"ticker": extra, "prefer_cache": False},
                        f"Ensure audited SEC cross-check for {extra}.",
                    ),
                ]
            )

        plan_steps: list[PlanStep] = []
        for idx, (obj, tname, targs, rat) in enumerate(raw_steps, start=1):
            if self.registry.has(tname):
                plan_steps.append(
                    PlanStep(
                        step_id=idx,
                        objective=obj,
                        tool_name=tname,
                        tool_args=targs,
                        rationale=rat,
                    )
                )
        return plan_steps


def _resolve_tickers(query: str, explicit: list[str]) -> list[str]:
    if explicit:
        return [t.strip().upper() for t in explicit if t.strip()]
    found: list[str] = []
    # Match $TICKER or uppercase 1-5 char symbols (optionally .NS/.BO)
    for m in re.findall(r"\$?([A-Z]{1,5}(?:\.(?:NS|BO))?)\b", query):
        if m not in COMMON_TICKER_STOPWORDS and m not in found:
            found.append(m)
    if not found:
        lower = query.lower()
        name_map = {
            "apple": "AAPL",
            "microsoft": "MSFT",
            "nvidia": "NVDA",
            "google": "GOOGL",
            "alphabet": "GOOGL",
            "meta": "META",
            "facebook": "META",
            "amazon": "AMZN",
            "tesla": "TSLA",
            "amd": "AMD",
            "intel": "INTC",
            "broadcom": "AVGO",
            "jpmorgan": "JPM",
            "reliance": "RELIANCE.NS",
            "tcs": "TCS.NS",
            "infosys": "INFY.NS",
        }
        for name, sym in name_map.items():
            if name in lower and sym not in found:
                found.append(sym)
    return found[:3] if found else ["AAPL"]


def _resolve_peers(primary: str, tickers: list[str], explicit_peers: list[str]) -> list[str]:
    peers: list[str] = []
    for p in explicit_peers + tickers[1:] + SECTOR_PEER_MAP.get(primary, ["MSFT", "GOOGL", "AMZN"]):
        pu = p.strip().upper()
        if pu and pu != primary and pu not in peers:
            peers.append(pu)
    return peers[:3]


def _call_signature(tool_name: str, args: dict[str, Any]) -> str:
    canonical = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _summarize_observation(env: ToolEnvelope) -> dict[str, Any]:
    preview: dict[str, Any] = {
        "source": env.source,
        "confidence": env.confidence,
        "fallback_used": env.fallback_used,
        "keys": list(env.data.keys())[:8],
    }
    if "current_price" in env.data:
        preview["current_price"] = env.data.get("current_price")
        preview["market_cap"] = env.data.get("market_cap")
    if "filings" in env.data and isinstance(env.data["filings"], list):
        preview["filings_count"] = len(env.data["filings"])
    if "articles" in env.data and isinstance(env.data["articles"], list):
        preview["articles_count"] = len(env.data["articles"])
    if "results" in env.data and isinstance(env.data["results"], list):
        preview["results_count"] = len(env.data["results"])
    if "peers" in env.data and isinstance(env.data["peers"], list):
        preview["peers_count"] = len(env.data["peers"])
    if "xbrl_metrics" in env.data and isinstance(env.data["xbrl_metrics"], dict):
        preview["xbrl_metric_keys"] = list(env.data["xbrl_metrics"].keys())[:8]
    if env.errors:
        preview["error_count"] = len(env.errors)
    return preview
