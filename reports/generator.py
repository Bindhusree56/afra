"""Module 5 — Investment Research Report Generator (Markdown, JSON, themed HTML, and PDF)."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

import markdown as md_lib
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from agent.schemas import CitationRecord, ConflictRecord, ToolEnvelope, TraceEvent, utc_now_iso
from tools.common import format_large_number

# Exact duochromatic design tokens
PALETTE = {
    "canvas": "#E5E8E2",
    "surface": "#E5E8EC",
    "accent": "#789575",
    "ink": "#303B3B",
    "muted": "#4A5A50",
    "warning": "#C8792C",
}


def _fmt_pct(val: Any) -> str:
    return f"{float(val):.2f}%" if isinstance(val, (int, float)) else "N/A"


def _fmt_num(val: Any, suffix: str = "") -> str:
    return f"{float(val):.2f}{suffix}" if isinstance(val, (int, float)) else "N/A"


def _fmt_price(val: Any) -> str:
    return f"${float(val):.2f}" if isinstance(val, (int, float)) else "N/A"


class ReportGenerator:
    """Produces institutional-grade Markdown, JSON, standalone HTML, and duochromatic PDF reports."""

    def generate(
        self,
        *,
        run_id: str,
        query: str,
        tickers: list[str],
        peer_tickers: list[str],
        tool_results: list[ToolEnvelope],
        synthesis: dict[str, Any],
        conflicts: list[ConflictRecord],
        citations: list[CitationRecord],
        trace: list[TraceEvent],
        planner_mode: str = "deterministic",
    ) -> dict[str, Any]:
        primary = synthesis.get("primary_ticker") or (tickers[0] if tickers else "N/A")
        company = synthesis.get("company_name") or primary
        quote = synthesis.get("quote") or {}
        ratios = synthesis.get("ratios") or {}
        sec_meta = synthesis.get("sec_metadata") or {}
        stmts = synthesis.get("financial_statements_summary") or []
        yoy = synthesis.get("yoy_growth") or {}
        tech = synthesis.get("technical") or {}
        peers = synthesis.get("peers") or {}
        macro = synthesis.get("macro") or {}
        tx = synthesis.get("transcript") or {}
        news = synthesis.get("news") or {}
        thesis = synthesis.get("thesis") or {}
        risks = synthesis.get("risk_factors") or []
        generated_utc = utc_now_iso()

        cite_map = {c.tool_name: c.tag for c in citations if c.tool_name}
        yf_tag = cite_map.get("market_quote_tool", "[yfinance]")
        r_tag = cite_map.get("valuation_ratios_tool", "[yfinance]")
        st_tag = cite_map.get("financial_statements_tool", "[yfinance]")
        sec_tag = cite_map.get("sec_filing_extractor", "[SEC EDGAR]")
        tx_tag = cite_map.get("earnings_transcript_tool", "[Earnings]")
        news_tag = cite_map.get("financial_news_tool", "[News]")
        peer_tag = cite_map.get("peer_comparison_tool", "[yfinance]")
        tech_tag = cite_map.get("technical_summary_tool", "[yfinance]")

        lines: list[str] = [
            f"# Investment Research Report: {company} ({primary})",
            "",
            f"**Run ID:** `{run_id}` | **Generated (UTC):** `{generated_utc}` | **Planner:** `{planner_mode}`  ",
            f"**Query:** {query}  ",
            f"**Research Stance:** **{synthesis.get('stance', 'Balanced / Neutral')}** | "
            f"**Audited Conflicts:** `{len(conflicts)}` | **Citations:** `{len(citations)}`",
            "",
            "---",
            "",
            "## 1. Executive Summary & Research Thesis",
            "",
            synthesis.get("executive_summary", ""),
            "",
            "### Scenario Matrix (Bull / Base / Bear)",
            "",
            "**Bull Case**",
        ]
        for pt in thesis.get("bull") or []:
            lines.append(f"- {pt}")
        lines.extend(["", "**Base Case**"])
        for pt in thesis.get("base") or []:
            lines.append(f"- {pt}")
        lines.extend(["", "**Bear Case**"])
        for pt in thesis.get("bear") or []:
            lines.append(f"- {pt}")

        # 2. Company Overview & Competitive Positioning
        lines.extend(
            [
                "",
                "## 2. Company Overview & Competitive Positioning",
                "",
                f"- **Company:** {company} (`{primary}`) {yf_tag}",
                f"- **Exchange / Sector / Industry:** {quote.get('exchange') or 'N/A'} | "
                f"{quote.get('sector') or 'N/A'} | {quote.get('industry') or 'N/A'} {yf_tag}",
                f"- **SEC CIK / Latest FY:** `{sec_meta.get('cik') or 'Non-SEC Filer'}` | "
                f"{sec_meta.get('fiscal_year_label') or 'N/A'} {sec_tag}",
                f"- **Employees:** {quote.get('employees') or 'N/A'} | "
                f"**Website:** {quote.get('website') or 'N/A'} {yf_tag}",
                f"- **52-Week Range:** {_fmt_price(quote.get('fifty_two_week_low'))} – "
                f"{_fmt_price(quote.get('fifty_two_week_high'))} | **Beta:** {_fmt_num(quote.get('beta'))} {yf_tag}",
                f"- **Analyst Consensus:** {str(quote.get('recommendation') or 'N/A').upper()} "
                f"(Mean Target: {_fmt_price(quote.get('analyst_target_mean'))}, n={quote.get('analyst_count') or 0}) {yf_tag}",
                "",
            ]
        )
        if quote.get("business_summary"):
            lines.append(f"> {quote['business_summary']} {yf_tag}")
            lines.append("")
        if macro.get("benchmarks"):
            b = macro["benchmarks"]
            lines.extend(
                [
                    "**Macro & Sector Benchmark Context**",
                    f"- Matched Sector ETF: `{macro.get('sector_etf', 'N/A')}` | "
                    f"1Y Alpha vs S&P 500: `{_fmt_pct(macro.get('alpha_vs_sp500_1y_pct'))}` | "
                    f"1Y Alpha vs Sector ETF: `{_fmt_pct(macro.get('alpha_vs_sector_1y_pct'))}` {yf_tag}",
                    f"- Benchmarks (1Y): S&P 500 `{_fmt_pct((b.get('sp500') or {}).get('return_1y_pct'))}` | "
                    f"NASDAQ `{_fmt_pct((b.get('nasdaq') or {}).get('return_1y_pct'))}` | "
                    f"VIX `{_fmt_num((b.get('vix') or {}).get('latest'))}` | "
                    f"US 10Y `{_fmt_num((b.get('us_10y_yield') or {}).get('latest'), '%')}` {yf_tag}",
                    "",
                ]
            )

        # 3. Financial Performance & Ratio Analysis
        lines.extend(
            [
                "## 3. Financial Performance & Ratio Analysis",
                "",
                "### Key Valuation & Profitability Ratios",
                "",
                "| Metric | Value | Source |",
                "| :--- | :---: | :--- |",
                f"| Current Price | {_fmt_price(quote.get('current_price'))} | {yf_tag} |",
                f"| Market Capitalization | {format_large_number(quote.get('market_cap'))} | {yf_tag} |",
                f"| Trailing P/E | {_fmt_num(ratios.get('trailing_pe'), 'x')} | {r_tag} |",
                f"| Forward P/E | {_fmt_num(ratios.get('forward_pe'), 'x')} | {r_tag} |",
                f"| EV / EBITDA | {_fmt_num(ratios.get('ev_to_ebitda'), 'x')} | {r_tag} |",
                f"| Price / Book | {_fmt_num(ratios.get('price_to_book'), 'x')} | {r_tag} |",
                f"| Gross Margin | {_fmt_pct(ratios.get('gross_margin_pct'))} | {r_tag} |",
                f"| Operating Margin | {_fmt_pct(ratios.get('operating_margin_pct'))} | {r_tag} |",
                f"| Net Profit Margin | {_fmt_pct(ratios.get('net_margin_pct'))} | {r_tag} |",
                f"| Return on Equity (ROE) | {_fmt_pct(ratios.get('roe_pct'))} | {r_tag} |",
                f"| Debt / Equity | {_fmt_num(ratios.get('debt_to_equity'), 'x')} | {r_tag} |",
                f"| Current Ratio | {_fmt_num(ratios.get('current_ratio'), 'x')} | {r_tag} |",
                f"| Free Cash Flow Yield | {_fmt_pct(ratios.get('fcf_yield_pct'))} | {r_tag} |",
                "",
            ]
        )

        if stmts:
            lines.extend(
                [
                    f"### Historical Annual Financial Summary {st_tag}",
                    "",
                    "| Period End | Revenue | Operating Income | Net Income | Diluted EPS | Free Cash Flow |",
                    "| :--- | :---: | :---: | :---: | :---: | :---: |",
                ]
            )
            for row in stmts[:4]:
                lines.append(
                    f"| {row.get('period_end', 'N/A')} | {format_large_number(row.get('revenue'))} | "
                    f"{format_large_number(row.get('operating_income'))} | {format_large_number(row.get('net_income'))} | "
                    f"{_fmt_price(row.get('eps_diluted'))} | {format_large_number(row.get('free_cash_flow'))} |"
                )
            lines.append("")
            if yoy.get("revenue_growth_pct") is not None or yoy.get("net_income_growth_pct") is not None:
                lines.append(
                    f"*Annual YoY Growth:* Revenue `{_fmt_pct(yoy.get('revenue_growth_pct'))}`, "
                    f"Net Income `{_fmt_pct(yoy.get('net_income_growth_pct'))}` {st_tag}"
                )
                lines.append("")

        if tech:
            lines.extend(
                [
                    f"### Technical & Momentum Snapshot {tech_tag}",
                    "",
                    f"- **Trend Signal:** `{str(tech.get('trend_signal', 'neutral')).upper()}` | "
                    f"**RSI-14:** `{_fmt_num(tech.get('rsi_14'))}` | "
                    f"**SMA 50 / 200:** `{_fmt_price(tech.get('sma_50'))}` / `{_fmt_price(tech.get('sma_200'))}` {tech_tag}",
                    f"- **1Y Return:** `{_fmt_pct(tech.get('return_1y_pct'))}` | "
                    f"**3M Return:** `{_fmt_pct(tech.get('return_3m_pct'))}` | "
                    f"**Annualized Volatility:** `{_fmt_pct(tech.get('annualized_volatility_pct'))}` | "
                    f"**Max Drawdown:** `{_fmt_pct(tech.get('max_drawdown_pct'))}` {tech_tag}",
                    "",
                ]
            )

        # 4. Earnings Call & Management Sentiment Highlights
        lines.extend(
            [
                "## 4. Earnings Call & Management Sentiment Highlights",
                "",
                f"- **Transcript Mode:** `{tx.get('mode', 'unavailable')}` | "
                f"**Management Sentiment:** `{str(tx.get('management_sentiment', 'neutral')).upper()}` "
                f"(Score: `{_fmt_num(tx.get('sentiment_score'))}`) {tx_tag}",
                f"- **News Aggregate Sentiment:** `{str(news.get('aggregate_sentiment', 'neutral')).upper()}` "
                f"(Score: `{_fmt_num(news.get('aggregate_sentiment_score'))}`, n={len(news.get('articles') or [])}) {news_tag}",
                "",
            ]
        )
        for hl in (tx.get("guidance_highlights") or [])[:5]:
            lines.append(f"- {hl} {tx_tag}")
        if not (tx.get("guidance_highlights")):
            lines.append("- No earnings transcript commentary was retrieved in this session.")
        if news.get("articles"):
            lines.extend(["", f"**Recent Timestamped News Catalysts {news_tag}**", ""])
            for art in news["articles"][:5]:
                pub = str(art.get("published_utc", ""))[:16].replace("T", " ")
                lines.append(
                    f"- `{pub} UTC` [{str(art.get('sentiment', 'neutral')).upper()}] "
                    f"{art.get('title', '')} *({art.get('publisher', 'News')})*"
                )
        lines.append("")

        # 5. Risk Factors
        lines.extend(["## 5. Risk Factors", ""])
        if risks:
            lines.extend(
                [
                    "| Category | Severity | Evidence / Description | Source |",
                    "| :--- | :---: | :--- | :--- |",
                ]
            )
            for rf in risks:
                desc = str(rf.get("description", "")).replace("|", "/")
                lines.append(
                    f"| {rf.get('category', 'Risk')} | {str(rf.get('severity', 'info')).upper()} | {desc} | {rf.get('citation', '')} |"
                )
        else:
            lines.append("No elevated risk factors extracted from current filings/feeds.")
        lines.append("")

        # 6. Peer Comparison Matrix
        lines.extend(["## 6. Peer Comparison Matrix", ""])
        peer_rows = peers.get("peers") or []
        if peer_rows:
            lines.extend(
                [
                    "| Ticker | Price | Market Cap | Trailing P/E | EV/EBITDA | ROE % | Net Margin % | Rev Growth % |",
                    "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
                ]
            )
            for pr in peer_rows:
                marker = " **(Target)**" if pr.get("ticker") == primary else ""
                lines.append(
                    f"| `{pr.get('ticker')}`{marker} | {_fmt_price(pr.get('price'))} | "
                    f"{format_large_number(pr.get('market_cap'))} | {_fmt_num(pr.get('trailing_pe'), 'x')} | "
                    f"{_fmt_num(pr.get('ev_to_ebitda'), 'x')} | {_fmt_pct(pr.get('roe_pct'))} | "
                    f"{_fmt_pct(pr.get('net_margin_pct'))} | {_fmt_pct(pr.get('revenue_growth_pct'))} |"
                )
            med = peers.get("peer_medians") or {}
            lines.append("")
            lines.append(
                f"*Peer Medians:* Trailing P/E `{_fmt_num(med.get('trailing_pe'), 'x')}` | "
                f"EV/EBITDA `{_fmt_num(med.get('ev_to_ebitda'), 'x')}` | "
                f"ROE `{_fmt_pct(med.get('roe_pct'))}` | "
                f"Net Margin `{_fmt_pct(med.get('net_margin_pct'))}` {peer_tag}"
            )
        else:
            lines.append("Peer comparison matrix unavailable for this query.")
        lines.append("")

        # 7. Data Conflict & Source Audit Log
        lines.extend(
            [
                "## 7. Data Conflict & Source Audit Log",
                "",
                "**Source Authority Hierarchy:** `1. SEC EDGAR` > `2. Official Earnings Transcript` > `3. Financial API (yfinance)` > `4. News / Web Search`",
                "",
            ]
        )
        if conflicts:
            lines.extend(
                [
                    "| Metric | Winning Source | Winning Value | Runner-Up Source | Runner-Up Value | Delta % | Severity | Rationale |",
                    "| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :--- |",
                ]
            )
            for c in conflicts:
                win_fmt = format_large_number(c.winning_value) if abs(c.winning_value) > 1000 else f"{c.winning_value:.2f}"
                run_fmt = format_large_number(c.runner_up_value) if abs(c.runner_up_value) > 1000 else f"{c.runner_up_value:.2f}"
                rat = c.resolution_rationale.replace("|", "/")
                lines.append(
                    f"| {c.metric} | {c.winning_source} | {win_fmt} | {c.runner_up_source} | "
                    f"{run_fmt} | **{c.delta_pct:.2f}%** | {c.severity.upper()} | {rat} |"
                )
        else:
            lines.append("Zero cross-source discrepancies exceeding the 2.0% threshold were detected in this run.")
        lines.append("")

        # 8. Verification & Citation Appendix
        lines.extend(
            [
                "## 8. Verification & Citation Appendix",
                "",
                "| ID | Inline Tag | Tool | Filing Date | Timestamp (UTC) | Confidence | Source URL |",
                "| :--- | :--- | :--- | :---: | :--- | :---: | :--- |",
            ]
        )
        for c in citations:
            url_str = f"[link]({c.url})" if c.url else "N/A"
            lines.append(
                f"| `{c.citation_id}` | `{c.tag}` | `{c.tool_name or 'N/A'}` | "
                f"{c.filing_date or '—'} | `{c.timestamp_utc}` | {c.confidence:.2f} | {url_str} |"
            )
        lines.append("")
        lines.append("---")
        lines.append("*Generated autonomously by Project 1A: Autonomous Financial Research Agent (AFRA). All numerical claims are sourced from live/cached real APIs with UTC timestamp hygiene. Informational research only — not investment advice.*")

        markdown_text = "\n".join(lines)
        report_json = {
            "run_id": run_id,
            "generated_at_utc": generated_utc,
            "query": query,
            "tickers": tickers,
            "peer_tickers": peer_tickers,
            "planner_mode": planner_mode,
            "headline": synthesis.get("headline"),
            "stance": synthesis.get("stance"),
            "executive_summary": synthesis.get("executive_summary"),
            "reconciled_metrics": synthesis.get("reconciled_metrics"),
            "quote": quote,
            "ratios": ratios,
            "financial_statements_summary": stmts,
            "technical": tech,
            "peers": peers,
            "comparison_rows": synthesis.get("comparison_rows") or [],
            "macro": macro,
            "transcript": tx,
            "news": news,
            "thesis": thesis,
            "risk_factors": risks,
            "conflicts": [c.model_dump() for c in conflicts],
            "citations": [c.model_dump() for c in citations],
            "sec_metadata": sec_meta,
            "tools_executed": len(tool_results),
            "trace_steps": len(trace),
        }
        return {"markdown": markdown_text, "json": report_json}

    def render_html(self, markdown_text: str, title: str = "AFRA Investment Research Report") -> str:
        """Render markdown report as a standalone duochromatic Pale Sage Ivory HTML document."""
        body = md_lib.markdown(markdown_text, extensions=["tables", "fenced_code"])
        safe_title = html.escape(title)
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{safe_title}</title>
<style>
  body {{
    font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
    background: {PALETTE["canvas"]};
    color: {PALETTE["ink"]};
    line-height: 1.62;
    max-width: 960px;
    margin: 0 auto;
    padding: 40px 28px;
  }}
  h1 {{ font-size: 1.9rem; border-bottom: 2px solid {PALETTE["accent"]}; padding-bottom: 10px; }}
  h2 {{ font-size: 1.28rem; color: {PALETTE["ink"]}; margin-top: 28px; border-left: 4px solid {PALETTE["accent"]}; padding-left: 10px; }}
  h3 {{ font-size: 1.05rem; color: {PALETTE["muted"]}; margin-top: 18px; }}
  code {{
    font-family: "JetBrains Mono", monospace;
    background: #DCE2D8;
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 0.85em;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 14px 0;
    background: #EEF1EC;
    border: 1px solid #C5CFC2;
    font-size: 0.86rem;
  }}
  th {{
    background: {PALETTE["accent"]};
    color: #F8FAF7;
    text-align: left;
    padding: 8px 10px;
    font-weight: 600;
  }}
  td {{
    padding: 7px 10px;
    border-bottom: 1px solid #D3DBD0;
    vertical-align: top;
  }}
  blockquote {{
    border-left: 3px solid {PALETTE["accent"]};
    background: #EDF0EA;
    margin: 12px 0;
    padding: 10px 14px;
    color: {PALETTE["muted"]};
  }}
  a {{ color: {PALETTE["accent"]}; text-decoration: none; border-bottom: 1px dotted {PALETTE["accent"]}; }}
  hr {{ border: none; border-top: 1px solid #C5CFC2; margin: 22px 0; }}
</style>
</head>
<body>
{body}
</body>
</html>"""

    def export_pdf(self, markdown_text: str, output_path: str | Path, title: str = "AFRA Report") -> Path:
        """Render a clean duochromatic PDF using ReportLab."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)

        doc = SimpleDocTemplate(
            str(out),
            pagesize=letter,
            leftMargin=0.6 * inch,
            rightMargin=0.6 * inch,
            topMargin=0.6 * inch,
            bottomMargin=0.6 * inch,
            title=title,
        )

        ink = colors.HexColor(PALETTE["ink"])
        sage = colors.HexColor(PALETTE["accent"])
        muted = colors.HexColor(PALETTE["muted"])
        surface = colors.HexColor("#EDF0EA")
        border = colors.HexColor("#C5CFC2")

        styles = getSampleStyleSheet()
        h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=ink, spaceAfter=8)
        h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, textColor=sage, spaceBefore=12, spaceAfter=5)
        h3 = ParagraphStyle("H3", parent=styles["Heading3"], fontName="Helvetica-Bold", fontSize=9.8, textColor=muted, spaceBefore=8, spaceAfter=4)
        body = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=8.4, textColor=ink, leading=11.5, spaceAfter=4)
        cell = ParagraphStyle("Cell", parent=styles["Normal"], fontName="Helvetica", fontSize=6.8, textColor=ink, leading=8.5)
        cell_hdr = ParagraphStyle("CellHdr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.0, textColor=colors.white, leading=8.8)

        def md_inline_to_rl(s: str) -> str:
            esc = html.escape(s)
            esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
            esc = re.sub(r"\*(.+?)\*", r"<i>\1</i>", esc)
            esc = re.sub(r"`(.+?)`", r"<font name='Courier'>\1</font>", esc)
            esc = re.sub(r"\[([^\]]+)\]\((https?://[^\)]+)\)", r"\1", esc)
            return esc

        story: list[Any] = []
        raw_lines = markdown_text.splitlines()
        i = 0
        while i < len(raw_lines):
            line = raw_lines[i].strip()
            if not line or line == "---":
                i += 1
                continue
            if line.startswith("# "):
                story.append(Paragraph(md_inline_to_rl(line[2:]), h1))
                i += 1
                continue
            if line.startswith("## "):
                story.append(Paragraph(md_inline_to_rl(line[3:]), h2))
                i += 1
                continue
            if line.startswith("### "):
                story.append(Paragraph(md_inline_to_rl(line[4:]), h3))
                i += 1
                continue
            if line.startswith("|") and i + 1 < len(raw_lines) and raw_lines[i + 1].strip().startswith("|"):
                tbl_lines = []
                while i < len(raw_lines) and raw_lines[i].strip().startswith("|"):
                    tbl_lines.append(raw_lines[i].strip())
                    i += 1
                parsed_rows = []
                for idx, tl in enumerate(tbl_lines):
                    if idx == 1 and re.match(r"^\|[\s:\-\|]+\|$", tl):
                        continue
                    cols = [c.strip() for c in tl.strip("|").split("|")]
                    parsed_rows.append(cols)
                if parsed_rows:
                    ncols = max(len(r) for r in parsed_rows)
                    col_width = (letter[0] - 1.2 * inch) / max(1, ncols)
                    data = []
                    for r_idx, row in enumerate(parsed_rows):
                        padded = row + [""] * (ncols - len(row))
                        st = cell_hdr if r_idx == 0 else cell
                        data.append([Paragraph(md_inline_to_rl(c[:180]), st) for c in padded])
                    t = Table(data, colWidths=[col_width] * ncols, repeatRows=1)
                    t.setStyle(
                        TableStyle(
                            [
                                ("BACKGROUND", (0, 0), (-1, 0), sage),
                                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, surface]),
                                ("GRID", (0, 0), (-1, -1), 0.35, border),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                            ]
                        )
                    )
                    story.append(t)
                    story.append(Spacer(1, 6))
                continue
            if line.startswith("- "):
                story.append(Paragraph(f"• {md_inline_to_rl(line[2:])}", body))
            elif line.startswith("> "):
                story.append(Paragraph(f"<i>{md_inline_to_rl(line[2:])}</i>", body))
            else:
                story.append(Paragraph(md_inline_to_rl(line), body))
            i += 1

        def _draw_bg(canvas: Any, _doc: Any) -> None:
            canvas.saveState()
            canvas.setFillColor(colors.HexColor("#F5F7F3"))
            canvas.rect(0, 0, letter[0], letter[1], stroke=0, fill=1)
            canvas.setFillColor(sage)
            canvas.rect(0, letter[1] - 0.12 * inch, letter[0], 0.12 * inch, stroke=0, fill=1)
            canvas.setFillColor(muted)
            canvas.setFont("Helvetica", 7)
            canvas.drawString(0.6 * inch, 0.32 * inch, "Project 1A · Autonomous Financial Research Agent (AFRA)")
            canvas.drawRightString(letter[0] - 0.6 * inch, 0.32 * inch, f"Page {canvas.getPageNumber()}")
            canvas.restoreState()

        doc.build(story, onFirstPage=_draw_bg, onLaterPages=_draw_bg)
        return out
