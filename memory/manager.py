"""Unified coordinator for the Three-Layer Memory System (Short-Term, ChromaDB, SQLite)."""

from __future__ import annotations

import json
from typing import Any

from agent.config import Settings, get_settings
from agent.schemas import AgentRunResult, ToolEnvelope
from memory.episodic import EpisodicMemory
from memory.long_term import LongTermMemory
from memory.short_term import ShortTermMemory


class ThreeLayerMemory:
    """Cohesive interface combining session scratchpad, vector DB, and episodic SQLite."""

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self.short_term = ShortTermMemory(token_budget=cfg.short_term_token_budget)
        self.long_term = LongTermMemory(persist_dir=cfg.chroma_path)
        self.episodic = EpisodicMemory(db_path=cfg.sqlite_path)

    def start_session(self, run_id: str, query: str, tickers: list[str]) -> None:
        self.short_term.start_session(run_id, query, tickers)

    def record_tool_observation(self, run_id: str, ticker: str, envelope: ToolEnvelope) -> None:
        summary = f"source={envelope.source}, confidence={envelope.confidence}, fallback={envelope.fallback_used}"
        self.short_term.add_observation(
            run_id,
            tool_name=envelope.tool_name,
            source=envelope.source,
            summary=summary,
            payload=envelope.data,
            timestamp_utc=envelope.timestamp_utc,
        )
        self.short_term.set(run_id, f"tool::{envelope.tool_name}::{ticker.upper()}", envelope.data)

        # Log telemetry in SQLite episodic memory
        self.episodic.log_tool_metric(
            run_id=run_id,
            tool_name=envelope.tool_name,
            ticker=ticker,
            source=envelope.source,
            success=bool(envelope.data) and envelope.confidence > 0,
            fallback_used=envelope.fallback_used,
            latency_ms=envelope.latency_ms,
            confidence=envelope.confidence,
            error_text="; ".join(envelope.errors) if envelope.errors else None,
            timestamp_utc=envelope.timestamp_utc,
        )

        # Embed high-signal text (SEC filing excerpts, earnings commentary, news) into ChromaDB
        if not envelope.data:
            return
        if envelope.tool_name == "sec_filing_extractor":
            item_1a = envelope.data.get("item_1a_risks_excerpt", "")
            item_7 = envelope.data.get("item_7_mda_excerpt", "")
            xbrl = envelope.data.get("xbrl_metrics", {})
            if item_1a:
                self.long_term.add_document(
                    text=item_1a,
                    ticker=ticker,
                    doc_type="sec_item_1a_risks",
                    source=envelope.source,
                    date_utc=envelope.timestamp_utc,
                )
            if item_7:
                self.long_term.add_document(
                    text=item_7,
                    ticker=ticker,
                    doc_type="sec_item_7_mda",
                    source=envelope.source,
                    date_utc=envelope.timestamp_utc,
                )
            if xbrl:
                self.long_term.add_document(
                    text=f"{ticker} SEC XBRL audited metrics ({envelope.source}): {json.dumps(xbrl, default=str)[:1600]}",
                    ticker=ticker,
                    doc_type="sec_xbrl_facts",
                    source=envelope.source,
                    date_utc=envelope.timestamp_utc,
                )
        elif envelope.tool_name == "earnings_transcript_tool":
            highlights = " ".join(envelope.data.get("guidance_highlights", []))
            if highlights:
                self.long_term.add_document(
                    text=highlights,
                    ticker=ticker,
                    doc_type="earnings_guidance",
                    source=envelope.source,
                    date_utc=envelope.timestamp_utc,
                )
        elif envelope.tool_name == "financial_news_tool":
            headlines = " | ".join(
                f"[{a.get('published_utc', '')[:10]}] {a.get('title', '')}"
                for a in envelope.data.get("articles", [])[:6]
            )
            if headlines:
                self.long_term.add_document(
                    text=headlines,
                    ticker=ticker,
                    doc_type="financial_news",
                    source=envelope.source,
                    date_utc=envelope.timestamp_utc,
                )

    def finalize_run(self, result: AgentRunResult) -> None:
        self.episodic.save_run(result.model_dump())
        if result.report_markdown and result.tickers:
            self.long_term.add_document(
                text=result.report_markdown[:2400],
                ticker=result.tickers[0],
                doc_type="research_report",
                source=f"AFRA/{result.run_id}",
                date_utc=result.completed_at_utc,
            )

    def get_session_stats(self, run_id: str, ticker: str) -> dict[str, Any]:
        st = self.short_term.snapshot(run_id)
        return {
            "short_term_tokens": st.get("estimated_tokens", 0),
            "short_term_compacted": st.get("compacted_count", 0),
            "long_term_chunks_total": self.long_term.count(),
            "episodic_runs_total": self.episodic.count_runs(),
            "ticker": ticker.upper(),
        }

    def inspect(self, ticker: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        """Return full inspector payload across all 3 memory layers for the frontend UI."""
        return {
            "short_term": self.short_term.snapshot(session_id),
            "long_term": {
                "total_chunks": self.long_term.count(),
                "recent_chunks": self.long_term.list_recent(limit=24, ticker=ticker),
            },
            "episodic": {
                "total_runs": self.episodic.count_runs(),
                "recent_runs": self.episodic.list_runs(limit=15),
                "tool_stats": self.episodic.get_tool_stats(),
                "recent_conflicts": self.episodic.get_recent_conflicts(limit=15),
            },
        }
