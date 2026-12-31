"""Unit tests for Module 3 (Three-Layer Memory: Short-Term, ChromaDB, SQLite)."""

from __future__ import annotations

from pathlib import Path

from memory.episodic import EpisodicMemory
from memory.long_term import LongTermMemory
from memory.short_term import ShortTermMemory


def test_short_term_memory_compaction():
    stm = ShortTermMemory(token_budget=100)
    stm.start_session("s1", "Analyze AAPL", ["AAPL"])
    for i in range(8):
        stm.add_observation(
            "s1",
            tool_name=f"tool_{i}",
            source="yfinance",
            summary=f"obs {i}",
            payload={"data": "x" * 160},
        )
    ctx = stm.get_context_window("s1")
    assert len(ctx["compacted_summaries"]) >= 1
    assert ctx["estimated_tokens"] <= 200  # retains minimum last 4 observations


def test_long_term_chromadb_persistence_and_filtering(tmp_path: Path):
    chroma_dir = tmp_path / "chroma"
    ltm = LongTermMemory(persist_dir=chroma_dir, collection_name="test_afra")
    written = ltm.add_document(
        text="Apple Inc reported strong Services revenue growth and highlighted supply chain tariff risks in Item 1A.",
        ticker="AAPL",
        doc_type="sec_item_1a_risks",
        source="SEC 10-K FY2025",
    )
    ltm.add_document(
        text="Microsoft Azure AI cloud demand accelerated with disciplined capital expenditure outlook.",
        ticker="MSFT",
        doc_type="earnings_guidance",
        source="Earnings Transcript",
    )
    assert written >= 1
    assert ltm.count() == 2

    hits = ltm.query("supply chain tariff risks", ticker="AAPL", top_k=2)
    assert len(hits) == 1
    assert hits[0]["metadata"]["ticker"] == "AAPL"
    assert hits[0]["similarity"] >= 0.0


def test_episodic_sqlite_cache_and_history(tmp_path: Path):
    db_file = tmp_path / "episodic.db"
    em = EpisodicMemory(db_path=db_file)
    em.save_cached_response(
        tool_name="market_quote_tool",
        ticker="NVDA",
        data={"current_price": 135.5},
        source="yfinance",
        source_url="https://finance.yahoo.com/quote/NVDA",
        timestamp_utc="2026-01-01T00:00:00Z",
        confidence=0.9,
    )
    cached = em.get_cached_response("market_quote_tool", "NVDA")
    assert cached is not None
    assert cached["data"]["current_price"] == 135.5

    em.save_run(
        {
            "run_id": "run_test1",
            "query": "Analyze NVDA",
            "tickers": ["NVDA"],
            "status": "completed",
            "total_latency_ms": 1200.0,
            "conflicts": [],
            "citations": [],
            "synthesis": {"stance": "Constructive / Bullish", "headline": "NVDA Bullish"},
            "eval_scorecard": {"overall_score": 92.5},
            "started_at_utc": "2026-01-01T00:00:00Z",
            "completed_at_utc": "2026-01-01T00:00:02Z",
        }
    )
    hist = em.get_ticker_history("NVDA")
    assert len(hist) == 1
    assert hist[0]["overall_score"] == 92.5
