"""Module 4 — Multi-Source Synthesis & Deterministic Conflict Resolution Engine.

Source Authority Hierarchy (strictly enforced):
    Rank 1: SEC EDGAR (10-K / 10-Q / 8-K XBRL audited filings)
    Rank 2: Official Earnings Transcript / Management Guidance
    Rank 3: Financial Market Data API (yfinance / broker feeds)
    Rank 4: News / Web Search Commentary
"""

from __future__ import annotations

import logging
from typing import Any

from agent.config import Settings, get_settings
from agent.llm_client import LLMClient
from agent.schemas import CitationRecord, ConflictRecord, ToolEnvelope, utc_now_iso
from tools.common import format_large_number, safe_float

logger = logging.getLogger("afra.synthesis")

SOURCE_AUTHORITY_ORDER = [
    (1, "SEC EDGAR"),
    (2, "Official Earnings Transcript"),
    (3, "Financial API (yfinance)"),
    (4, "News / Web Search"),
]


def _authority_rank(source_label: str) -> int:
    s = (source_label or "").lower()
    if "sec " in s or "10-k" in s or "10-q" in s or "edgar" in s:
        return 1
    if "transcript" in s or "earnings call" in s:
        return 2
    if "yfinance" in s or "yahoo" in s or "api" in s:
        return 3
    return 4


def _authority_name(rank: int) -> str:
    return {
        1: "SEC EDGAR (Rank 1 — Audited Regulatory Filing)",
        2: "Official Earnings Transcript (Rank 2 — Management Disclosure)",
        3: "Financial API / yfinance (Rank 3 — Aggregated Market Feed)",
        4: "News / Web Search (Rank 4 — Secondary Commentary)",
    }.get(rank, "Secondary Source")


class SynthesisEngine:
    """Cross-verifies metrics across sources, flags >2% conflicts, and produces cited synthesis."""

    def __init__(self, settings: Settings | None = None, llm_client: LLMClient | None = None) -> None:
        self.settings = settings or get_settings()
        self.llm = llm_client or LLMClient(self.settings)
        self.conflict_threshold_pct = self.settings.agent_conflict_threshold_pct

    async def synthesize(
        self,
        *,
        query: str,
        tickers: list[str],
        peer_tickers: list[str],
        tool_results: list[ToolEnvelope],
        prior_episodes: list[dict[str, Any]] | None = None,
        cached_sec_chunks: list[dict[str, Any]] | None = None,
        simulate_conflict: bool = False,
        as_of_utc: str | None = None,
    ) -> dict[str, Any]:
        primary = tickers[0]
        by_tool: dict[str, ToolEnvelope] = {}
        ticker_quotes: dict[str, dict[str, Any]] = {}
        ticker_ratios: dict[str, dict[str, Any]] = {}
        ticker_sec: dict[str, dict[str, Any]] = {}

        for env in tool_results:
            tkr = str(env.data.get("ticker", primary)).upper() if env.data else primary
            if env.tool_name not in by_tool or (env.data and not by_tool[env.tool_name].data):
                by_tool[env.tool_name] = env
            if env.tool_name == "market_quote_tool" and env.data:
                ticker_quotes[tkr] = env.data
            elif env.tool_name == "valuation_ratios_tool" and env.data:
                ticker_ratios[tkr] = env.data
            elif env.tool_name == "sec_filing_extractor" and env.data:
                ticker_sec[tkr] = env.data

        # Enforce timestamp hygiene (zero look-ahead filter on news if as_of_utc provided)
        cutoff_utc = as_of_utc or utc_now_iso()

        # Build auditable citation registry
        citations = self._build_citations(tool_results)
        cite_by_tool = {c.tool_name: c.tag for c in citations if c.tool_name}

        # Detect cross-source conflicts for primary ticker
        conflicts = self._detect_conflicts(
            ticker=primary,
            tool_results=tool_results,
            simulate_conflict=simulate_conflict,
        )

        # Pull structured facts
        quote = ticker_quotes.get(primary) or (by_tool.get("market_quote_tool").data if by_tool.get("market_quote_tool") else {})
        ratios = ticker_ratios.get(primary) or (by_tool.get("valuation_ratios_tool").data if by_tool.get("valuation_ratios_tool") else {})
        sec_ext = ticker_sec.get(primary) or (by_tool.get("sec_filing_extractor").data if by_tool.get("sec_filing_extractor") else {})
        sec_search = by_tool.get("sec_edgar_search").data if by_tool.get("sec_edgar_search") else {}
        stmts = by_tool.get("financial_statements_tool").data if by_tool.get("financial_statements_tool") else {}
        tech = by_tool.get("technical_summary_tool").data if by_tool.get("technical_summary_tool") else {}
        peers = by_tool.get("peer_comparison_tool").data if by_tool.get("peer_comparison_tool") else {}
        macro = by_tool.get("macro_context_tool").data if by_tool.get("macro_context_tool") else {}
        news = by_tool.get("financial_news_tool").data if by_tool.get("financial_news_tool") else {}
        transcript = by_tool.get("earnings_transcript_tool").data if by_tool.get("earnings_transcript_tool") else {}
        web = by_tool.get("web_search_tool").data if by_tool.get("web_search_tool") else {}

        # Look-ahead timestamp filter on news articles
        articles = [
            a for a in (news.get("articles") or [])
            if str(a.get("published_utc", "")) <= cutoff_utc or not as_of_utc
        ]

        # Reconciled headline metrics (preferring winning SEC source over yfinance when available)
        xbrl = sec_ext.get("xbrl_metrics") or {}
        sec_tag = cite_by_tool.get("sec_filing_extractor", "[SEC EDGAR]")
        yf_tag = cite_by_tool.get("market_quote_tool", "[yfinance]")
        ratio_tag = cite_by_tool.get("valuation_ratios_tool", "[yfinance]")
        news_tag = cite_by_tool.get("financial_news_tool", "[News]")
        tx_tag = cite_by_tool.get("earnings_transcript_tool", "[Earnings]")

        reconciled = {
            "revenue": {
                "value": (xbrl.get("revenue") or {}).get("value") or quote.get("total_revenue"),
                "source_tag": sec_tag if (xbrl.get("revenue") or {}).get("value") else yf_tag,
            },
            "net_income": {
                "value": (xbrl.get("net_income") or {}).get("value") or quote.get("net_income"),
                "source_tag": sec_tag if (xbrl.get("net_income") or {}).get("value") else yf_tag,
            },
            "eps_diluted": {
                "value": (xbrl.get("eps_diluted") or {}).get("value") or quote.get("trailing_eps"),
                "source_tag": sec_tag if (xbrl.get("eps_diluted") or {}).get("value") else yf_tag,
            },
            "long_term_debt": {
                "value": (xbrl.get("long_term_debt") or {}).get("value") or quote.get("total_debt"),
                "source_tag": sec_tag if (xbrl.get("long_term_debt") or {}).get("value") else yf_tag,
            },
            "market_cap": {
                "value": quote.get("market_cap"),
                "source_tag": yf_tag,
            },
            "current_price": {
                "value": quote.get("current_price"),
                "source_tag": yf_tag,
            },
        }

        # Deterministic stance & Bull/Base/Bear scenario synthesis from REAL numbers
        stance, score_components = self._compute_stance(ratios, tech, macro, news, transcript, quote)
        company_name = quote.get("company_name") or sec_search.get("company_name") or primary

        bull_points = self._build_bull_case(primary, quote, ratios, tech, macro, transcript, yf_tag, ratio_tag, tx_tag)
        base_points = self._build_base_case(primary, quote, ratios, reconciled, peers, sec_tag, yf_tag, ratio_tag)
        bear_points = self._build_bear_case(primary, quote, ratios, tech, sec_ext, articles, conflicts, sec_tag, news_tag, ratio_tag)

        # Risk factors sourced from 10-K excerpt + negative news + data conflicts
        risk_factors = self._extract_risk_factors(sec_ext, articles, conflicts, tech, ratios, sec_tag, news_tag, ratio_tag)

        rev_str = format_large_number(reconciled["revenue"]["value"])
        ni_str = format_large_number(reconciled["net_income"]["value"])
        mcap_str = format_large_number(reconciled["market_cap"]["value"])
        price = quote.get("current_price")
        price_str = f"${price:.2f}" if isinstance(price, (int, float)) else "N/A"
        pe = ratios.get("trailing_pe")
        pe_str = f"{pe:.2f}x" if isinstance(pe, (int, float)) else "N/A"

        exec_summary = (
            f"**{company_name} ({primary})** trades at **{price_str}** {yf_tag} with a market capitalization "
            f"of **{mcap_str}** {yf_tag} and trailing P/E of **{pe_str}** {ratio_tag}. "
            f"Reconciled latest annual revenue stands at **{rev_str}** {reconciled['revenue']['source_tag']} "
            f"with net income of **{ni_str}** {reconciled['net_income']['source_tag']}. "
            f"Based on quantitative fundamentals, valuation vs. peers, technical momentum, and sentiment signals, "
            f"our research stance is **{stance}**."
        )
        if conflicts:
            exec_summary += (
                f" Automated cross-source auditing detected **{len(conflicts)} data conflict(s)** exceeding the "
                f"{self.conflict_threshold_pct:.1f}% threshold; each was deterministically resolved via the "
                f"Source Authority Hierarchy."
            )
        if prior_episodes:
            exec_summary += (
                f" Episodic memory surfaced **{len(prior_episodes)} prior run(s)** on {primary} for longitudinal continuity."
            )

        # Optional LLM polishing (strictly grounded in collected facts, never overrides numbers)
        if self.llm.provider != "deterministic":
            llm_summary = await self.llm.complete_text(
                system_prompt=(
                    "You are a senior equity research editor. Rewrite the executive summary in 3-4 crisp "
                    "sentences preserving EVERY exact number and EVERY inline citation tag like [SEC 10-K FY2025] "
                    "or [yfinance] verbatim. Do NOT introduce any new numbers."
                ),
                user_prompt=f"Query: {query}\nDraft: {exec_summary}\nConflicts: {len(conflicts)}",
                temperature=0.1,
                timeout=18.0,
            )
            if llm_summary and "[" in llm_summary and primary in llm_summary:
                exec_summary = llm_summary.strip()

        headline = f"{company_name} ({primary}): {stance} — {price_str} | MCap {mcap_str} | {len(conflicts)} Conflict(s) Audited"

        # Head-to-head comparison matrix if multiple tickers requested
        comparison_rows = []
        for t in tickers:
            tq = ticker_quotes.get(t, {})
            tr = ticker_ratios.get(t, {})
            ts = (ticker_sec.get(t, {}) or {}).get("xbrl_metrics") or {}
            if tq or tr:
                comparison_rows.append(
                    {
                        "ticker": t,
                        "price": tq.get("current_price"),
                        "market_cap": tq.get("market_cap"),
                        "trailing_pe": tr.get("trailing_pe"),
                        "ev_to_ebitda": tr.get("ev_to_ebitda"),
                        "roe_pct": tr.get("roe_pct"),
                        "net_margin_pct": tr.get("net_margin_pct"),
                        "revenue_sec": (ts.get("revenue") or {}).get("value") or tq.get("total_revenue"),
                    }
                )

        synthesis = {
            "headline": headline,
            "stance": stance,
            "stance_scores": score_components,
            "executive_summary": exec_summary,
            "company_name": company_name,
            "primary_ticker": primary,
            "tickers": tickers,
            "peer_tickers": peer_tickers,
            "as_of_utc": cutoff_utc,
            "reconciled_metrics": reconciled,
            "quote": quote,
            "ratios": ratios,
            "sec_metadata": {
                "cik": sec_search.get("cik") or sec_ext.get("cik"),
                "fiscal_year_label": sec_ext.get("fiscal_year_label"),
                "filing_date": sec_ext.get("filing_date"),
                "filing_url": sec_ext.get("filing_url"),
                "recent_filings": (sec_search.get("filings") or [])[:6],
                "item_1a_excerpt": sec_ext.get("item_1a_risks_excerpt", ""),
                "item_7_excerpt": sec_ext.get("item_7_mda_excerpt", ""),
            },
            "financial_statements_summary": stmts.get("annual_summary") or [],
            "yoy_growth": stmts.get("yoy_growth") or {},
            "technical": tech,
            "peers": peers,
            "comparison_rows": comparison_rows,
            "macro": macro,
            "transcript": transcript,
            "news": {
                "articles": articles[:8],
                "aggregate_sentiment": news.get("aggregate_sentiment", "neutral"),
                "aggregate_sentiment_score": news.get("aggregate_sentiment_score", 0.0),
            },
            "web_catalysts": (web.get("results") or [])[:5],
            "thesis": {
                "bull": bull_points,
                "base": base_points,
                "bear": bear_points,
            },
            "risk_factors": risk_factors,
            "authority_hierarchy": [
                {"rank": r, "source": n} for r, n in SOURCE_AUTHORITY_ORDER
            ],
            "prior_episodes": prior_episodes or [],
            "cached_sec_chunks_count": len(cached_sec_chunks or []),
        }
        return {"synthesis": synthesis, "conflicts": conflicts, "citations": citations}

    def _build_citations(self, tool_results: list[ToolEnvelope]) -> list[CitationRecord]:
        citations: list[CitationRecord] = []
        seen: set[str] = set()
        for idx, env in enumerate(tool_results, start=1):
            if not env.data or env.confidence <= 0:
                continue
            tag = f"[{env.source}]"
            key = f"{env.tool_name}:{env.source}:{env.data.get('ticker', '')}"
            if key in seen:
                continue
            seen.add(key)
            filing_date = env.data.get("filing_date") or (
                (env.data.get("latest_10k") or {}).get("filing_date")
                if isinstance(env.data.get("latest_10k"), dict)
                else None
            )
            citations.append(
                CitationRecord(
                    citation_id=f"C{len(citations) + 1:02d}",
                    tag=tag,
                    source_name=env.source,
                    url=env.source_url or env.data.get("filing_url"),
                    filing_date=filing_date,
                    timestamp_utc=env.timestamp_utc,
                    ticker=str(env.data.get("ticker")) if env.data.get("ticker") else None,
                    tool_name=env.tool_name,
                    confidence=env.confidence,
                )
            )
        return citations

    def _detect_conflicts(
        self,
        *,
        ticker: str,
        tool_results: list[ToolEnvelope],
        simulate_conflict: bool = False,
    ) -> list[ConflictRecord]:
        """Compare overlapping metrics across SEC EDGAR vs yfinance and apply Authority Hierarchy."""
        observations: dict[str, list[tuple[str, int, float, str]]] = {
            "Revenue": [],
            "Net Income": [],
            "Diluted EPS": [],
            "Long-Term / Total Debt": [],
        }

        for env in tool_results:
            if not env.data or env.confidence <= 0:
                continue
            tkr = str(env.data.get("ticker", ticker)).upper()
            if tkr != ticker.upper():
                continue
            rank = _authority_rank(env.source)

            if env.tool_name == "sec_filing_extractor":
                xbrl = env.data.get("xbrl_metrics") or {}
                for field, label in [
                    ("revenue", "Revenue"),
                    ("net_income", "Net Income"),
                    ("eps_diluted", "Diluted EPS"),
                    ("long_term_debt", "Long-Term / Total Debt"),
                ]:
                    val = safe_float((xbrl.get(field) or {}).get("value"))
                    if val is not None and val != 0:
                        observations[label].append((env.source, rank, val, env.timestamp_utc))

            elif env.tool_name in ("market_quote_tool", "valuation_ratios_tool"):
                mapping = [
                    ("total_revenue", "Revenue"),
                    ("net_income", "Net Income"),
                    ("trailing_eps", "Diluted EPS"),
                    ("eps_diluted", "Diluted EPS"),
                    ("total_debt", "Long-Term / Total Debt"),
                ]
                for field, label in mapping:
                    val = safe_float(env.data.get(field))
                    if val is not None and val != 0:
                        observations[label].append((env.source, rank, val, env.timestamp_utc))

            elif env.tool_name == "financial_statements_tool":
                annual = env.data.get("annual_summary") or []
                if annual:
                    latest = annual[0]
                    for field, label in [
                        ("revenue", "Revenue"),
                        ("net_income", "Net Income"),
                        ("eps_diluted", "Diluted EPS"),
                        ("total_debt", "Long-Term / Total Debt"),
                    ]:
                        val = safe_float(latest.get(field))
                        if val is not None and val != 0:
                            observations[label].append((f"{env.source} (Annual Stmt)", rank, val, env.timestamp_utc))

        # Challenge 6 stress test: inject an explicit synthetic API-vs-filing discrepancy
        # strictly labeled as a stress-test probe while keeping SEC EDGAR's real figure untouched.
        if simulate_conflict and observations["Revenue"]:
            sec_or_first = sorted(observations["Revenue"], key=lambda x: x[1])[0]
            injected_val = round(sec_or_first[2] * 0.915, 2)  # -8.5% forced mismatch
            observations["Revenue"].append(
                ("Simulated Mismatched API Feed (Stress Test)", 3, injected_val, utc_now_iso())
            )
        if simulate_conflict and observations["Diluted EPS"]:
            sec_or_first_eps = sorted(observations["Diluted EPS"], key=lambda x: x[1])[0]
            injected_eps = round(sec_or_first_eps[2] * 1.11, 2)  # +11% forced mismatch
            observations["Diluted EPS"].append(
                ("Simulated Mismatched API Feed (Stress Test)", 3, injected_eps, utc_now_iso())
            )

        conflicts: list[ConflictRecord] = []
        for metric, entries in observations.items():
            # Deduplicate by source label, keep first
            unique: list[tuple[str, int, float, str]] = []
            seen_src: set[str] = set()
            for e in entries:
                if e[0] not in seen_src:
                    seen_src.add(e[0])
                    unique.append(e)
            if len(unique) < 2:
                continue

            # Sort by Authority Hierarchy (Rank 1 wins)
            unique.sort(key=lambda x: x[1])
            winner = unique[0]
            for challenger in unique[1:]:
                denom = abs(winner[2]) if abs(winner[2]) > 1e-9 else 1.0
                delta_abs = abs(winner[2] - challenger[2])
                delta_pct = round((delta_abs / denom) * 100.0, 2)
                if delta_pct > self.conflict_threshold_pct:
                    severity = "high" if delta_pct >= 10.0 else "warning"
                    rationale = (
                        f"Selected {winner[0]} ({_authority_name(winner[1])}) over {challenger[0]} "
                        f"({delta_pct:.2f}% delta exceeds {self.conflict_threshold_pct:.1f}% threshold). "
                        f"Note: FY audited filings may legitimately differ from TTM API figures."
                    )
                    conflicts.append(
                        ConflictRecord(
                            metric=metric,
                            ticker=ticker,
                            winning_source=winner[0],
                            winning_value=round(winner[2], 2),
                            runner_up_source=challenger[0],
                            runner_up_value=round(challenger[2], 2),
                            delta_abs=round(delta_abs, 2),
                            delta_pct=delta_pct,
                            threshold_pct=self.conflict_threshold_pct,
                            severity=severity,  # type: ignore[arg-type]
                            resolution_rationale=rationale,
                            timestamp_utc=utc_now_iso(),
                        )
                    )
        return conflicts

    def _compute_stance(
        self,
        ratios: dict[str, Any],
        tech: dict[str, Any],
        macro: dict[str, Any],
        news: dict[str, Any],
        transcript: dict[str, Any],
        quote: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        score = 0
        details: dict[str, str] = {}

        margin = safe_float(ratios.get("net_margin_pct"))
        if margin is not None:
            if margin >= 18:
                score += 2
                details["profitability"] = "strong"
            elif margin >= 8:
                score += 1
                details["profitability"] = "healthy"
            else:
                score -= 1
                details["profitability"] = "compressed"

        rev_g = safe_float(ratios.get("revenue_growth_pct"))
        if rev_g is not None:
            if rev_g >= 15:
                score += 2
                details["growth"] = "accelerating"
            elif rev_g >= 5:
                score += 1
                details["growth"] = "moderate"
            elif rev_g < 0:
                score -= 2
                details["growth"] = "contracting"

        trend = tech.get("trend_signal")
        if trend == "bullish":
            score += 1
            details["technicals"] = "bullish"
        elif trend == "bearish":
            score -= 1
            details["technicals"] = "bearish"
        else:
            details["technicals"] = "neutral"

        alpha = safe_float(macro.get("alpha_vs_sp500_1y_pct"))
        if alpha is not None:
            score += 1 if alpha > 3 else (-1 if alpha < -5 else 0)

        sent = safe_float(news.get("aggregate_sentiment_score")) or 0.0
        tx_sent = safe_float(transcript.get("sentiment_score")) or 0.0
        combined_sent = (sent + tx_sent) / 2.0
        if combined_sent > 0.12:
            score += 1
            details["sentiment"] = "positive"
        elif combined_sent < -0.12:
            score -= 1
            details["sentiment"] = "cautious"
        else:
            details["sentiment"] = "neutral"

        target_mean = safe_float(quote.get("analyst_target_mean"))
        price = safe_float(quote.get("current_price"))
        upside = round(((target_mean - price) / price) * 100.0, 2) if (target_mean and price and price > 0) else None
        if upside is not None:
            if upside >= 12:
                score += 1
            elif upside <= -10:
                score -= 1

        stance = "Constructive / Bullish" if score >= 3 else ("Cautious / Bearish" if score <= -1 else "Balanced / Neutral")
        return stance, {"composite_signal": score, "analyst_implied_upside_pct": upside, **details}

    def _build_bull_case(self, ticker: str, quote: dict, ratios: dict, tech: dict, macro: dict, tx: dict, yf_t: str, r_t: str, tx_t: str) -> list[str]:
        pts: list[str] = []
        if ratios.get("roe_pct") is not None:
            pts.append(f"Capital efficiency remains compelling with ROE of {ratios['roe_pct']:.1f}% and operating margin of {ratios.get('operating_margin_pct') or 0:.1f}% {r_t}.")
        if ratios.get("revenue_growth_pct") is not None:
            pts.append(f"Top-line expansion of {ratios['revenue_growth_pct']:.1f}% YoY demonstrates durable product demand {r_t}.")
        if macro.get("alpha_vs_sp500_1y_pct") is not None:
            pts.append(f"{ticker} delivered {macro['alpha_vs_sp500_1y_pct']:+.1f}% 1Y relative alpha vs. S&P 500 ({macro.get('sector_etf', 'Sector')} ETF benchmark) {yf_t}.")
        if quote.get("analyst_target_mean") and quote.get("current_price"):
            up = ((quote["analyst_target_mean"] - quote["current_price"]) / quote["current_price"]) * 100.0
            pts.append(f"Consensus mean price target of ${quote['analyst_target_mean']:.2f} implies {up:+.1f}% potential vs. spot {yf_t}.")
        if tx.get("management_sentiment") == "positive":
            pts.append(f"Earnings call commentary carries a positive tone (score {tx.get('sentiment_score', 0):+.2f}) {tx_t}.")
        if not pts:
            pts.append(f"Healthy market liquidity and institutional coverage support {ticker} upside execution {yf_t}.")
        return pts[:4]

    def _build_base_case(self, ticker: str, quote: dict, ratios: dict, reconciled: dict, peers: dict, sec_t: str, yf_t: str, r_t: str) -> list[str]:
        pts: list[str] = [
            f"Core revenue anchor of {format_large_number(reconciled['revenue']['value'])} {reconciled['revenue']['source_tag']} and net income of {format_large_number(reconciled['net_income']['value'])} {reconciled['net_income']['source_tag']}."
        ]
        if ratios.get("trailing_pe") is not None:
            p_med = (peers.get("peer_medians") or {}).get("trailing_pe")
            if p_med:
                pts.append(f"Valuation at {ratios['trailing_pe']:.2f}x trailing P/E vs. peer median {p_med:.2f}x {r_t}.")
            else:
                pts.append(f"Trades at {ratios['trailing_pe']:.2f}x trailing P/E and {ratios.get('forward_pe') or 'N/A'}x forward P/E {r_t}.")
        if ratios.get("fcf_yield_pct") is not None:
            pts.append(f"Free cash flow generation of {format_large_number(ratios.get('free_cash_flow'))} ({ratios['fcf_yield_pct']:.2f}% FCF yield) supports buybacks/R&D {r_t}.")
        if quote.get("beta") is not None:
            pts.append(f"Systematic volatility reflected in beta of {quote['beta']:.2f} across a 52-week range of ${quote.get('fifty_two_week_low') or 'N/A'}–${quote.get('fifty_two_week_high') or 'N/A'} {yf_t}.")
        return pts[:4]

    def _build_bear_case(self, ticker: str, quote: dict, ratios: dict, tech: dict, sec_ext: dict, articles: list, conflicts: list, sec_t: str, n_t: str, r_t: str) -> list[str]:
        pts: list[str] = []
        if tech.get("max_drawdown_pct") is not None:
            pts.append(f"Historical 1Y peak-to-trough drawdown of {tech['max_drawdown_pct']:.1f}% with {tech.get('annualized_volatility_pct', 0):.1f}% annualized volatility {r_t}.")
        if ratios.get("debt_to_equity") is not None and ratios["debt_to_equity"] > 1.0:
            pts.append(f"Elevated leverage with Debt-to-Equity at {ratios['debt_to_equity']:.2f}x increases rate sensitivity {r_t}.")
        if ratios.get("ev_to_ebitda") is not None and ratios["ev_to_ebitda"] > 20:
            pts.append(f"Multiple compression risk at {ratios['ev_to_ebitda']:.2f}x EV/EBITDA if growth normalizes {r_t}.")
        neg_news = [a for a in articles if a.get("sentiment") == "negative"]
        if neg_news:
            pts.append(f"Recent bearish media catalyst: \"{neg_news[0]['title'][:110]}\" {n_t}.")
        if conflicts:
            pts.append(f"{len(conflicts)} cross-source accounting conflict(s) (>2% delta) require close review before high-conviction sizing {sec_t}.")
        if not pts:
            pts.append(f"Macro tightening, competitive pricing pressure, and regulatory scrutiny remain key downside risks for {ticker} {sec_t}.")
        return pts[:4]

    def _extract_risk_factors(self, sec_ext: dict, articles: list, conflicts: list, tech: dict, ratios: dict, sec_t: str, n_t: str, r_t: str) -> list[dict[str, str]]:
        risks: list[dict[str, str]] = []
        excerpt = (sec_ext.get("item_1a_risks_excerpt") or "").strip()
        if excerpt:
            risks.append(
                {
                    "category": "SEC Item 1A Filing Risk",
                    "severity": "high",
                    "description": excerpt[:380] + ("..." if len(excerpt) > 380 else ""),
                    "citation": sec_t,
                }
            )
        if conflicts:
            risks.append(
                {
                    "category": "Data Integrity / Source Conflict",
                    "severity": "warning",
                    "description": f"{len(conflicts)} financial metric(s) diverged >{self.conflict_threshold_pct:.1f}% across sources; reconciled via authority hierarchy.",
                    "citation": "[Conflict Audit]",
                }
            )
        for art in [a for a in articles if a.get("sentiment") == "negative"][:2]:
            risks.append(
                {
                    "category": "Market / News Catalyst Risk",
                    "severity": "warning",
                    "description": f"{art.get('title', '')} ({art.get('publisher', 'News')}, {str(art.get('published_utc', ''))[:10]})",
                    "citation": n_t,
                }
            )
        if tech.get("annualized_volatility_pct") is not None:
            risks.append(
                {
                    "category": "Volatility & Drawdown Risk",
                    "severity": "info" if tech["annualized_volatility_pct"] < 30 else "warning",
                    "description": f"1Y annualized volatility of {tech['annualized_volatility_pct']:.1f}% and max drawdown of {tech.get('max_drawdown_pct', 0):.1f}% (RSI-14: {tech.get('rsi_14', 'N/A')}).",
                    "citation": r_t,
                }
            )
        if ratios.get("debt_to_equity") is not None:
            risks.append(
                {
                    "category": "Balance Sheet & Leverage Risk",
                    "severity": "warning" if ratios["debt_to_equity"] > 1.5 else "info",
                    "description": f"Debt-to-Equity ratio of {ratios['debt_to_equity']:.2f}x with current ratio of {ratios.get('current_ratio', 'N/A')}x.",
                    "citation": r_t,
                }
            )
        return risks[:6]
