"""Unit tests for Modules 4, 5, and 6 (Synthesis conflict resolution, Reports, 21-Metric Evaluator)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.schemas import AgentPhase, AgentRunResult, PlanStep, ToolEnvelope, TraceEvent
from eval.evaluator import FinancialAgentEvaluator
from reports.generator import ReportGenerator
from synthesis.engine import SynthesisEngine


def _sample_envelopes() -> list[ToolEnvelope]:
    return [
        ToolEnvelope(
            tool_name="sec_filing_extractor",
            source="SEC 10-K FY2025",
            source_url="https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json",
            confidence=0.98,
            data={
                "ticker": "AAPL",
                "fiscal_year_label": "FY2025",
                "filing_date": "2025-11-01",
                "xbrl_metrics": {
                    "revenue": {"value": 400_000_000_000},
                    "net_income": {"value": 100_000_000_000},
                    "eps_diluted": {"value": 6.50},
                    "long_term_debt": {"value": 90_000_000_000},
                },
                "item_1a_risks_excerpt": "Global supply chain concentration and regulatory antitrust actions pose material risks.",
            },
        ),
        ToolEnvelope(
            tool_name="market_quote_tool",
            source="yfinance",
            source_url="https://finance.yahoo.com/quote/AAPL",
            confidence=0.90,
            data={
                "ticker": "AAPL",
                "company_name": "Apple Inc.",
                "current_price": 225.0,
                "market_cap": 3_400_000_000_000,
                "total_revenue": 420_000_000_000,  # +5% conflict vs SEC 400B
                "net_income": 100_500_000_000,  # 0.5% below 2% threshold
                "trailing_eps": 6.55,
                "total_debt": 90_500_000_000,
                "beta": 1.2,
                "fifty_two_week_low": 165.0,
                "fifty_two_week_high": 240.0,
                "analyst_target_mean": 255.0,
            },
        ),
        ToolEnvelope(
            tool_name="valuation_ratios_tool",
            source="yfinance",
            confidence=0.88,
            data={
                "ticker": "AAPL",
                "trailing_pe": 34.3,
                "forward_pe": 29.8,
                "ev_to_ebitda": 24.1,
                "price_to_book": 42.0,
                "gross_margin_pct": 46.2,
                "operating_margin_pct": 31.4,
                "net_margin_pct": 25.0,
                "roe_pct": 145.0,
                "revenue_growth_pct": 8.5,
                "debt_to_equity": 1.45,
                "current_ratio": 0.98,
                "free_cash_flow": 105_000_000_000,
                "fcf_yield_pct": 3.09,
            },
        ),
        ToolEnvelope(
            tool_name="financial_news_tool",
            source="Google News RSS",
            confidence=0.78,
            data={
                "ticker": "AAPL",
                "aggregate_sentiment": "positive",
                "aggregate_sentiment_score": 0.25,
                "articles": [
                    {
                        "title": "Apple Services hit record growth amid tariff scrutiny",
                        "publisher": "Reuters",
                        "published_utc": "2025-12-01T12:00:00Z",
                        "sentiment": "negative",
                        "sentiment_score": -0.2,
                    }
                ],
            },
        ),
    ]


@pytest.mark.asyncio
async def test_synthesis_conflict_report_and_evaluator(tmp_path: Path):
    engine = SynthesisEngine()
    envs = _sample_envelopes()
    out = await engine.synthesize(
        query="Analyze AAPL",
        tickers=["AAPL"],
        peer_tickers=["MSFT", "GOOGL"],
        tool_results=envs,
        simulate_conflict=False,
    )
    conflicts = out["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0].metric == "Revenue"
    assert conflicts[0].winning_source == "SEC 10-K FY2025"
    assert conflicts[0].delta_pct == 5.0

    reporter = ReportGenerator()
    bundle = reporter.generate(
        run_id="run_test_eval",
        query="Analyze AAPL",
        tickers=["AAPL"],
        peer_tickers=["MSFT", "GOOGL"],
        tool_results=envs,
        synthesis=out["synthesis"],
        conflicts=conflicts,
        citations=out["citations"],
        trace=[],
    )
    md = bundle["markdown"]
    assert "## 1. Executive Summary & Research Thesis" in md
    assert "## 7. Data Conflict & Source Audit Log" in md
    assert "## 8. Verification & Citation Appendix" in md

    html_doc = reporter.render_html(md, title="AAPL Test")
    assert "#E5E8E2" in html_doc

    pdf_file = reporter.export_pdf(md, tmp_path / "aapl_test.pdf", title="AAPL Test")
    assert pdf_file.exists() and pdf_file.stat().st_size > 1000

    res = AgentRunResult(
        run_id="run_test_eval",
        query="Analyze AAPL",
        tickers=["AAPL"],
        planner_mode="deterministic",
        started_at_utc="2025-12-01T12:00:00Z",
        completed_at_utc="2025-12-01T12:00:10Z",
        total_latency_ms=10_000,
        iterations=4,
        plan=[PlanStep(step_id=1, objective="q", tool_name="market_quote_tool", rationale="r")],
        trace=[
            TraceEvent(run_id="r", seq=1, phase=AgentPhase.PLAN, summary="p"),
            TraceEvent(run_id="r", seq=2, phase=AgentPhase.THINK, summary="t"),
            TraceEvent(run_id="r", seq=3, phase=AgentPhase.ACT, summary="a"),
            TraceEvent(run_id="r", seq=4, phase=AgentPhase.OBSERVE, summary="o"),
            TraceEvent(run_id="r", seq=5, phase=AgentPhase.SYNTHESIZE, summary="s"),
        ],
        tool_results=envs,
        conflicts=conflicts,
        citations=out["citations"],
        synthesis=out["synthesis"],
        report_markdown=md,
        report_json=bundle["json"],
    )
    evaluator = FinancialAgentEvaluator()
    scorecard = evaluator.evaluate(result=res)
    assert scorecard["metric_count"] == 21
    assert 0 <= scorecard["overall_score"] <= 100
    assert "accuracy_grounding" in scorecard["pillars"]
    sc_md = evaluator.render_markdown_scorecard(scorecard)
    assert "Overall ZT Readiness Score" in sc_md
