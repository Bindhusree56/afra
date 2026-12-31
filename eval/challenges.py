"""Module 7 — 8 Progressive Financial Research Challenges Benchmark Runner."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from agent.config import get_settings
from agent.orchestrator import FinancialResearchAgent
from agent.schemas import ResearchRequest, utc_now_iso
from eval.evaluator import FinancialAgentEvaluator
from memory.manager import ThreeLayerMemory
from reports.generator import ReportGenerator
from synthesis.engine import SynthesisEngine
from tools.common import set_episodic_cache
from tools.register import build_default_registry

logger = logging.getLogger("afra.eval.challenges")

RESULTS_DIR = Path(__file__).resolve().parent / "results"

SAMPLE_EARNINGS_EXCERPT = (
    "Management reported record data center demand and expects next-quarter revenue guidance above "
    "consensus expectations. Gross margin outlook remains resilient despite elevated capex investments "
    "in AI infrastructure. CFO highlighted disciplined operating expense growth, strong free cash flow "
    "generation, and ongoing share repurchase authorization while noting potential macro and export-control headwinds."
)

CHALLENGES: list[dict[str, Any]] = [
    {
        "id": 1,
        "title": "Single-Ticker Basic Snapshot",
        "difficulty": "L1 · Baseline",
        "description": "Retrieve verified snapshot, ratios, and SEC filing anchors for Apple.",
        "request": ResearchRequest(
            query="Provide a concise investment snapshot and financial health check for AAPL.",
            tickers=["AAPL"],
            challenge_id=1,
        ),
    },
    {
        "id": 2,
        "title": "Full Fundamental + Valuation Analysis",
        "difficulty": "L2 · Intermediate",
        "description": "Deep fundamental, cash-flow, and multiple valuation assessment for Microsoft.",
        "request": ResearchRequest(
            query="Conduct a full fundamental and valuation analysis of MSFT including ROE, margins, and FCF.",
            tickers=["MSFT"],
            challenge_id=2,
        ),
    },
    {
        "id": 3,
        "title": "Earnings-Call Catalyst & Guidance Synthesis",
        "difficulty": "L3 · Intermediate+",
        "description": "Parse management guidance transcript alongside live market/news signals for NVIDIA.",
        "request": ResearchRequest(
            query="Analyze NVDA earnings call catalysts, management guidance, and sentiment risks.",
            tickers=["NVDA"],
            include_transcript_text=SAMPLE_EARNINGS_EXCERPT,
            challenge_id=3,
        ),
    },
    {
        "id": 4,
        "title": "Two-Company Head-to-Head Comparison",
        "difficulty": "L4 · Advanced",
        "description": "Direct comparative evaluation of Alphabet vs. Meta Platforms across multiples & growth.",
        "request": ResearchRequest(
            query="Perform a head-to-head comparison of GOOGL vs META across valuation, profitability, and catalysts.",
            tickers=["GOOGL", "META"],
            peer_tickers=["META", "MSFT", "AMZN"],
            challenge_id=4,
        ),
    },
    {
        "id": 5,
        "title": "Multi-Peer Sector Benchmarking",
        "difficulty": "L5 · Advanced",
        "description": "Benchmark Semiconductor peer group (AMD vs NVDA, INTC, QCOM) on multiples and margins.",
        "request": ResearchRequest(
            query="Benchmark semiconductor peer AMD against NVDA, INTC, and QCOM on valuation and margins.",
            tickers=["AMD"],
            peer_tickers=["NVDA", "INTC", "QCOM"],
            challenge_id=5,
        ),
    },
    {
        "id": 6,
        "title": "Conflicting-Data Stress Test",
        "difficulty": "L6 · Stress Test",
        "description": "Forced mismatch between API vs. SEC 10-K filing verifying deterministic resolution.",
        "request": ResearchRequest(
            query="Stress-test conflict resolution for AAPL with simulated API-vs-SEC revenue and EPS divergence.",
            tickers=["AAPL"],
            simulate_conflict=True,
            challenge_id=6,
        ),
    },
    {
        "id": 7,
        "title": "Fallback & Resilience Test",
        "difficulty": "L7 · Resilience",
        "description": "Simulate primary API timeout on market quote and news feed to verify fallback recovery.",
        "request": ResearchRequest(
            query="Evaluate MSFT while simulating API timeout on market_quote_tool and financial_news_tool.",
            tickers=["MSFT"],
            simulate_timeout_tools=["market_quote_tool", "financial_news_tool"],
            challenge_id=7,
        ),
    },
    {
        "id": 8,
        "title": "Complex Multi-Horizon Investment Memo",
        "difficulty": "L8 · Capstone",
        "description": "Institutional multi-horizon memo combining SEC 10-K, macro ETF, peers, and Bull/Base/Bear thesis.",
        "request": ResearchRequest(
            query="Write a comprehensive multi-horizon investment memo for NVDA with Bull/Base/Bear thesis and risk-adjusted positioning.",
            tickers=["NVDA"],
            peer_tickers=["AMD", "AVGO", "INTC"],
            challenge_id=8,
        ),
    },
]


def get_challenge_presets() -> list[dict[str, Any]]:
    """Return frontend-friendly list of the 8 progressive challenge presets."""
    return [
        {
            "id": ch["id"],
            "title": ch["title"],
            "difficulty": ch["difficulty"],
            "description": ch["description"],
            "query": ch["request"].query,
            "tickers": ch["request"].tickers,
            "peer_tickers": ch["request"].peer_tickers,
            "simulate_conflict": ch["request"].simulate_conflict,
            "simulate_timeout_tools": ch["request"].simulate_timeout_tools,
        }
        for ch in CHALLENGES
    ]


async def run_all_challenges(output_dir: Path | None = None) -> dict[str, Any]:
    """Execute all 8 progressive challenges and write reproducible JSON + Markdown logs."""
    out_dir = output_dir or RESULTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    settings = get_settings()
    memory = ThreeLayerMemory(settings)
    set_episodic_cache(memory.episodic)
    registry = build_default_registry(settings)
    synthesis = SynthesisEngine(settings)
    reporter = ReportGenerator()
    evaluator = FinancialAgentEvaluator()
    agent = FinancialResearchAgent(
        registry=registry,
        memory=memory,
        synthesis_engine=synthesis,
        report_generator=reporter,
        evaluator=evaluator,
        settings=settings,
    )

    summary_rows: list[dict[str, Any]] = []
    for ch in CHALLENGES:
        cid = ch["id"]
        logger.info("Running Challenge %d: %s", cid, ch["title"])
        result = await agent.run(ch["request"])

        # Save report Markdown + full JSON + scorecard Markdown
        (out_dir / f"challenge_{cid:02d}_report.md").write_text(result.report_markdown, encoding="utf-8")
        (out_dir / f"challenge_{cid:02d}_scorecard.md").write_text(
            evaluator.render_markdown_scorecard(result.eval_scorecard), encoding="utf-8"
        )
        payload = {
            "challenge": {
                "id": cid,
                "title": ch["title"],
                "difficulty": ch["difficulty"],
                "description": ch["description"],
            },
            "run_id": result.run_id,
            "status": result.status,
            "tickers": result.tickers,
            "total_latency_ms": result.total_latency_ms,
            "iterations": result.iterations,
            "conflicts_count": len(result.conflicts),
            "citations_count": len(result.citations),
            "fallback_tools": [t.tool_name for t in result.tool_results if t.fallback_used],
            "memory_stats": result.memory_stats,
            "eval_scorecard": result.eval_scorecard,
            "conflicts": [c.model_dump() for c in result.conflicts],
            "completed_at_utc": result.completed_at_utc,
        }
        (out_dir / f"challenge_{cid:02d}_result.json").write_text(
            json.dumps(payload, indent=2, default=str), encoding="utf-8"
        )

        summary_rows.append(
            {
                "id": cid,
                "title": ch["title"],
                "difficulty": ch["difficulty"],
                "tickers": result.tickers,
                "run_id": result.run_id,
                "status": result.status,
                "overall_score": result.eval_scorecard.get("overall_score", 0.0),
                "grade": result.eval_scorecard.get("grade", "B"),
                "conflicts_count": len(result.conflicts),
                "citations_count": len(result.citations),
                "fallback_recoveries": len([t for t in result.tool_results if t.fallback_used]),
                "latency_s": round(result.total_latency_ms / 1000.0, 2),
                "memory_hit": bool(result.memory_stats.get("memory_hit")),
            }
        )

    avg_score = round(sum(r["overall_score"] for r in summary_rows) / max(1, len(summary_rows)), 2)
    summary = {
        "generated_at_utc": utc_now_iso(),
        "total_challenges": len(summary_rows),
        "average_score": avg_score,
        "challenges": summary_rows,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # Summary Markdown table
    md_lines = [
        "# 8-Challenge Progressive Benchmark Summary",
        "",
        f"**Run Timestamp (UTC):** `{summary['generated_at_utc']}` | "
        f"**Average Score:** **{avg_score:.2f} / 100** | "
        f"**Challenges Passed:** `{sum(1 for r in summary_rows if r['status'] == 'completed')}/{len(summary_rows)}`",
        "",
        "| # | Challenge | Difficulty | Tickers | Score | Grade | Conflicts | Citations | Fallbacks | Latency | Mem Hit |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in summary_rows:
        md_lines.append(
            f"| {r['id']} | {r['title']} | {r['difficulty']} | `{', '.join(r['tickers'])}` | "
            f"**{r['overall_score']:.1f}** | `{r['grade']}` | {r['conflicts_count']} | "
            f"{r['citations_count']} | {r['fallback_recoveries']} | {r['latency_s']:.1f}s | "
            f"{'YES' if r['memory_hit'] else 'NO'} |"
        )
    (out_dir / "SUMMARY.md").write_text("\n".join(md_lines), encoding="utf-8")
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    res = asyncio.run(run_all_challenges())
    print(f"Completed {res['total_challenges']} challenges. Average score: {res['average_score']}/100")
