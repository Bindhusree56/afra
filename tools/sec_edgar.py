"""Real SEC EDGAR API tools (data.sec.gov) with fair-access User-Agent and XBRL extraction."""

from __future__ import annotations

import logging
import re
import warnings
from typing import Any

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from pydantic import BaseModel, Field

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from agent.config import get_settings
from agent.schemas import ToolEnvelope
from tools.common import (
    http_get_with_backoff,
    load_real_snapshot,
    normalize_timestamp_utc,
    safe_float,
    save_real_snapshot,
    utc_now_iso,
)

logger = logging.getLogger("afra.tools.sec_edgar")

_CIK_CACHE: dict[str, dict[str, str]] = {}


class SecSearchInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15, description="Stock ticker symbol, e.g. AAPL")
    forms: list[str] = Field(
        default_factory=lambda: ["10-K", "10-Q", "8-K"],
        description="SEC form types to retrieve",
    )
    limit: int = Field(default=10, ge=1, le=25)


class SecExtractorInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15, description="Stock ticker symbol")
    prefer_cache: bool = Field(default=False, description="Use cached real snapshot if fresh")
    extract_narrative: bool = Field(
        default=True,
        description="Attempt to extract Item 1A Risk Factors / Item 7 MD&A excerpts from latest 10-K",
    )


async def _lookup_cik(ticker: str) -> dict[str, str] | None:
    """Resolve ticker -> 10-digit zero-padded CIK via SEC official company_tickers.json."""
    clean = ticker.upper().strip()
    if "." in clean:
        # Non-US exchanges (e.g., .NS / .BO) are not SEC filers
        return None
    if not _CIK_CACHE:
        settings = get_settings()
        resp = await http_get_with_backoff(
            "https://www.sec.gov/files/company_tickers.json",
            headers={"User-Agent": settings.sec_user_agent},
            timeout=15.0,
        )
        payload = resp.json()
        for entry in payload.values():
            sym = str(entry.get("ticker", "")).upper()
            cik = str(entry.get("cik_str", "")).zfill(10)
            _CIK_CACHE[sym] = {
                "cik": cik,
                "title": str(entry.get("title", sym)),
                "ticker": sym,
            }
    return _CIK_CACHE.get(clean)


async def sec_edgar_search(args: SecSearchInput) -> ToolEnvelope:
    """Search SEC EDGAR for company CIK and recent 10-K / 10-Q / 8-K filings."""
    ticker = args.ticker.upper().strip()
    settings = get_settings()
    try:
        cik_info = await _lookup_cik(ticker)
        if not cik_info:
            return ToolEnvelope(
                tool_name="sec_edgar_search",
                data={
                    "ticker": ticker,
                    "cik": None,
                    "company_name": ticker,
                    "filings": [],
                    "note": "Ticker not found in SEC EDGAR (non-US filer or ADR/OTC symbol).",
                },
                source="SEC EDGAR",
                source_url="https://www.sec.gov/files/company_tickers.json",
                timestamp_utc=utc_now_iso(),
                confidence=0.35,
            )

        cik = cik_info["cik"]
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        resp = await http_get_with_backoff(
            url,
            headers={"User-Agent": settings.sec_user_agent},
            timeout=18.0,
        )
        sub = resp.json()
        recent = sub.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        filing_dates = recent.get("filingDate", [])
        report_dates = recent.get("reportDate", [])
        accession_numbers = recent.get("accessionNumber", [])
        primary_docs = recent.get("primaryDocument", [])
        descriptions = recent.get("primaryDocDescription", [])

        wanted = {f.upper() for f in args.forms}
        filings: list[dict[str, Any]] = []
        cik_int = str(int(cik))
        for i, form in enumerate(forms):
            if form.upper() not in wanted:
                continue
            acc = accession_numbers[i] if i < len(accession_numbers) else ""
            acc_nodash = acc.replace("-", "")
            doc = primary_docs[i] if i < len(primary_docs) else ""
            doc_url = (
                f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{doc}"
                if acc_nodash and doc
                else None
            )
            fdate = filing_dates[i] if i < len(filing_dates) else ""
            rdate = report_dates[i] if i < len(report_dates) else fdate
            filings.append(
                {
                    "form": form,
                    "filing_date": fdate,
                    "report_date": rdate,
                    "timestamp_utc": normalize_timestamp_utc(fdate),
                    "accession_number": acc,
                    "primary_document": doc,
                    "description": descriptions[i] if i < len(descriptions) else "",
                    "url": doc_url,
                }
            )
            if len(filings) >= args.limit:
                break

        data = {
            "ticker": ticker,
            "cik": cik,
            "company_name": sub.get("name", cik_info["title"]),
            "sic": sub.get("sic"),
            "sic_description": sub.get("sicDescription"),
            "fiscal_year_end": sub.get("fiscalYearEnd"),
            "exchange": (sub.get("exchanges") or [None])[0],
            "filings": filings,
            "latest_10k": next((f for f in filings if f["form"] == "10-K"), None),
            "latest_10q": next((f for f in filings if f["form"] == "10-Q"), None),
        }
        ts = utc_now_iso()
        save_real_snapshot("sec_edgar_search", ticker, data, "SEC EDGAR", url, ts, 0.98)
        return ToolEnvelope(
            tool_name="sec_edgar_search",
            data=data,
            source="SEC EDGAR",
            source_url=url,
            timestamp_utc=ts,
            confidence=0.98,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("sec_edgar_search failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("sec_edgar_search", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="sec_edgar_search",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.72,
                fallback_used=True,
                fallback_reason=f"SEC EDGAR live request failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="sec_edgar_search",
            data={},
            source="SEC EDGAR",
            confidence=0.0,
            errors=[f"SEC EDGAR search failed: {exc}"],
        )


def _latest_annual_fact(
    us_gaap: dict[str, Any],
    concepts: list[str],
    unit_keys: tuple[str, ...] = ("USD", "USD/shares"),
) -> dict[str, Any] | None:
    """Extract the most recent annual (10-K / FY) XBRL fact from companyfacts JSON."""
    best: dict[str, Any] | None = None
    for concept in concepts:
        node = us_gaap.get(concept)
        if not node:
            continue
        units = node.get("units", {})
        for ukey in unit_keys:
            items = units.get(ukey, [])
            if not items:
                continue
            annual = [
                it
                for it in items
                if it.get("form") in ("10-K", "10-K/A")
                and it.get("val") is not None
                and (it.get("fp") == "FY" or it.get("frame", "").startswith("CY"))
            ]
            # Prefer full-year duration when start/end present (avoid quarterly slices labeled 10-K)
            candidates = []
            for it in annual:
                start = it.get("start")
                end = it.get("end")
                if start and end:
                    try:
                        # Rough duration filter: >= 320 days for flow metrics
                        from datetime import date

                        dur = (date.fromisoformat(end) - date.fromisoformat(start)).days
                        if dur < 320:
                            continue
                    except ValueError:
                        pass
                candidates.append(it)
            pool = candidates if candidates else annual
            if not pool:
                continue
            pool.sort(key=lambda x: (x.get("end", ""), x.get("filed", "")), reverse=True)
            top = pool[0]
            val = safe_float(top.get("val"))
            if val is None:
                continue
            rec = {
                "concept": concept,
                "value": val,
                "unit": ukey,
                "fy": top.get("fy"),
                "fp": top.get("fp"),
                "period_end": top.get("end"),
                "filed_date": top.get("filed"),
                "form": top.get("form"),
                "timestamp_utc": normalize_timestamp_utc(top.get("filed") or top.get("end")),
            }
            if best is None or (rec["period_end"] or "") > (best["period_end"] or ""):
                best = rec
        if best is not None and best.get("period_end", "") >= "2024":
            return best
    return best


def _extract_section_excerpt(html_text: str, heading_pattern: str, max_chars: int = 1800) -> str:
    """Best-effort extraction of Item 1A / Item 7 text from a 10-K HTML document."""
    soup = BeautifulSoup(html_text[:800_000], "lxml")
    for tag in soup(["script", "style", "table"]):
        tag.decompose()
    plain = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    matches = list(re.finditer(heading_pattern, plain, re.IGNORECASE))
    # Skip Table of Contents match (usually very early) if a later body match exists
    chosen = None
    for m in matches:
        if m.start() > 4000:
            chosen = m
            break
    if chosen is None and matches:
        chosen = matches[-1]
    if not chosen:
        return ""
    snippet = plain[chosen.start() : chosen.start() + max_chars].strip()
    return snippet


async def sec_filing_extractor(args: SecExtractorInput) -> ToolEnvelope:
    """Extract audited XBRL metrics and Item 1A/Item 7 excerpts from SEC EDGAR."""
    ticker = args.ticker.upper().strip()
    settings = get_settings()

    if args.prefer_cache:
        cached = load_real_snapshot("sec_filing_extractor", ticker)
        if cached and cached.get("data"):
            return ToolEnvelope(
                tool_name="sec_filing_extractor",
                data=cached["data"],
                source=f"sqlite_cache({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=float(cached.get("confidence", 0.94)),
                fallback_used=True,
                fallback_reason="Served from cached real SEC EDGAR snapshot to avoid redundant download.",
            )

    try:
        cik_info = await _lookup_cik(ticker)
        if not cik_info:
            return ToolEnvelope(
                tool_name="sec_filing_extractor",
                data={
                    "ticker": ticker,
                    "xbrl_metrics": {},
                    "item_1a_risks_excerpt": "",
                    "item_7_mda_excerpt": "",
                    "note": "No SEC EDGAR XBRL facts available for this symbol.",
                },
                source="SEC EDGAR XBRL",
                timestamp_utc=utc_now_iso(),
                confidence=0.3,
            )

        cik = cik_info["cik"]
        facts_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        resp = await http_get_with_backoff(
            facts_url,
            headers={"User-Agent": settings.sec_user_agent},
            timeout=22.0,
        )
        facts = resp.json()
        us_gaap = facts.get("facts", {}).get("us-gaap", {})

        metrics_map = {
            "revenue": _latest_annual_fact(
                us_gaap,
                [
                    "RevenueFromContractWithCustomerExcludingAssessedTax",
                    "Revenues",
                    "SalesRevenueNet",
                    "TotalRevenuesAndOtherIncome",
                ],
                ("USD",),
            ),
            "net_income": _latest_annual_fact(us_gaap, ["NetIncomeLoss", "ProfitLoss"], ("USD",)),
            "operating_income": _latest_annual_fact(us_gaap, ["OperatingIncomeLoss"], ("USD",)),
            "eps_diluted": _latest_annual_fact(us_gaap, ["EarningsPerShareDiluted"], ("USD/shares",)),
            "eps_basic": _latest_annual_fact(us_gaap, ["EarningsPerShareBasic"], ("USD/shares",)),
            "total_assets": _latest_annual_fact(us_gaap, ["Assets"], ("USD",)),
            "total_liabilities": _latest_annual_fact(us_gaap, ["Liabilities"], ("USD",)),
            "stockholders_equity": _latest_annual_fact(
                us_gaap,
                ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
                ("USD",),
            ),
            "long_term_debt": _latest_annual_fact(
                us_gaap,
                ["LongTermDebtNoncurrent", "LongTermDebt", "DebtAndCapitalLeaseObligations"],
                ("USD",),
            ),
            "cash_and_equivalents": _latest_annual_fact(
                us_gaap,
                ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"],
                ("USD",),
            ),
            "operating_cash_flow": _latest_annual_fact(
                us_gaap,
                ["NetCashProvidedByUsedInOperatingActivities"],
                ("USD",),
            ),
            "capex": _latest_annual_fact(
                us_gaap,
                ["PaymentsToAcquirePropertyPlantAndEquipment"],
                ("USD",),
            ),
            "gross_profit": _latest_annual_fact(us_gaap, ["GrossProfit"], ("USD",)),
            "current_assets": _latest_annual_fact(us_gaap, ["AssetsCurrent"], ("USD",)),
            "current_liabilities": _latest_annual_fact(us_gaap, ["LiabilitiesCurrent"], ("USD",)),
            "depreciation_amortization": _latest_annual_fact(
                us_gaap,
                ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"],
                ("USD",),
            ),
            "shares_diluted": _latest_annual_fact(
                us_gaap,
                ["WeightedAverageNumberOfDilutedSharesOutstanding", "CommonStockSharesOutstanding"],
                ("shares",),
            ),
        }
        # Fallback for shares outstanding from SEC DEI taxonomy
        if not metrics_map["shares_diluted"]:
            dei = facts.get("facts", {}).get("dei", {})
            dei_shares = dei.get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
            if dei_shares:
                dei_shares_sorted = sorted(dei_shares, key=lambda x: (x.get("end", ""), x.get("filed", "")), reverse=True)
                top_sh = dei_shares_sorted[0]
                sh_val = safe_float(top_sh.get("val"))
                if sh_val:
                    metrics_map["shares_diluted"] = {
                        "concept": "dei:EntityCommonStockSharesOutstanding",
                        "value": sh_val,
                        "unit": "shares",
                        "fy": top_sh.get("fy"),
                        "fp": top_sh.get("fp"),
                        "period_end": top_sh.get("end"),
                        "filed_date": top_sh.get("filed"),
                        "form": top_sh.get("form"),
                        "timestamp_utc": normalize_timestamp_utc(top_sh.get("filed") or top_sh.get("end")),
                    }
        xbrl_metrics = {k: v for k, v in metrics_map.items() if v is not None}

        # Derive latest filing metadata label
        rev_meta = xbrl_metrics.get("revenue") or xbrl_metrics.get("net_income") or {}
        fy_label = rev_meta.get("fy") or (rev_meta.get("period_end", "")[:4] or "latest")
        filing_date = rev_meta.get("filed_date", "")

        item_1a_excerpt = ""
        item_7_excerpt = ""
        filing_url = None
        if args.extract_narrative:
            search_env = await sec_edgar_search(SecSearchInput(ticker=ticker, forms=["10-K"], limit=3))
            latest_10k = search_env.data.get("latest_10k") if search_env.data else None
            if latest_10k and latest_10k.get("url"):
                filing_url = latest_10k["url"]
                try:
                    html_resp = await http_get_with_backoff(
                        filing_url,
                        headers={"User-Agent": settings.sec_user_agent},
                        timeout=16.0,
                        max_retries=1,
                    )
                    html_text = html_resp.text
                    item_1a_excerpt = _extract_section_excerpt(
                        html_text, r"Item\s+1A[\.\s:\-—]+Risk\s+Factors", max_chars=2200
                    )
                    item_7_excerpt = _extract_section_excerpt(
                        html_text,
                        r"Item\s+7[\.\s:\-—]+Management.s\s+Discussion\s+and\s+Analysis",
                        max_chars=2200,
                    )
                except Exception as html_exc:  # noqa: BLE001
                    logger.info("10-K narrative excerpt skipped for %s: %s", ticker, html_exc)

        data = {
            "ticker": ticker,
            "cik": cik,
            "company_name": facts.get("entityName", cik_info["title"]),
            "fiscal_year_label": f"FY{fy_label}",
            "filing_date": filing_date,
            "filing_url": filing_url,
            "xbrl_metrics": xbrl_metrics,
            "item_1a_risks_excerpt": item_1a_excerpt,
            "item_7_mda_excerpt": item_7_excerpt,
            "extracted_metric_count": len(xbrl_metrics),
        }
        ts = utc_now_iso()
        source_label = f"SEC 10-K FY{fy_label}"
        save_real_snapshot("sec_filing_extractor", ticker, data, source_label, filing_url or facts_url, ts, 0.98)
        return ToolEnvelope(
            tool_name="sec_filing_extractor",
            data=data,
            source=source_label,
            source_url=filing_url or facts_url,
            timestamp_utc=ts,
            confidence=0.98,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("sec_filing_extractor failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("sec_filing_extractor", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="sec_filing_extractor",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.78,
                fallback_used=True,
                fallback_reason=f"Live SEC XBRL request failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="sec_filing_extractor",
            data={},
            source="SEC EDGAR XBRL",
            confidence=0.0,
            errors=[f"SEC filing extraction failed: {exc}"],
        )
