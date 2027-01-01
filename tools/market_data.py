"""Market quote, financial statements, and valuation ratio tools backed by live yfinance."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pandas as pd
import yfinance as yf
from pydantic import BaseModel, Field

from agent.schemas import ToolEnvelope
from tools.common import (
    load_real_snapshot,
    normalize_timestamp_utc,
    safe_float,
    safe_round,
    save_real_snapshot,
    utc_now_iso,
)

logger = logging.getLogger("afra.tools.market_data")


class TickerInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15, description="Ticker symbol, e.g. MSFT")


def _df_to_records(df: pd.DataFrame | None, max_cols: int = 4) -> dict[str, dict[str, float | None]]:
    """Convert yfinance statement DataFrame into clean UTC-dated JSON dictionary."""
    if df is None or df.empty:
        return {}
    out: dict[str, dict[str, float | None]] = {}
    cols = list(df.columns)[:max_cols]
    for col in cols:
        col_key = normalize_timestamp_utc(col)[:10]
        row_map: dict[str, float | None] = {}
        for idx in df.index:
            val = safe_float(df.loc[idx, col])
            if val is not None:
                row_map[str(idx)] = round(val, 2)
        out[col_key] = row_map
    return out


def _fetch_chart_fallback_sync(ticker: str) -> dict[str, Any]:
    """Reliable real-data fallback using Yahoo Chart API (history) which works on cloud IPs."""
    hist = yf.Ticker(ticker).history(period="1y", interval="1d")
    if hist is None or hist.empty:
        return {}
    close = hist["Close"].dropna()
    if close.empty:
        return {}
    latest = float(close.iloc[-1])
    prev = float(close.iloc[-2]) if len(close) >= 2 else latest
    chg = round(((latest - prev) / prev) * 100.0, 2) if prev > 0 else 0.0
    vol = float(hist["Volume"].dropna().iloc[-1]) if "Volume" in hist and not hist["Volume"].dropna().empty else None
    avg_vol = float(hist["Volume"].dropna().tail(30).mean()) if "Volume" in hist and not hist["Volume"].dropna().empty else None
    high_52 = float(hist["High"].dropna().max()) if "High" in hist else float(close.max())
    low_52 = float(hist["Low"].dropna().min()) if "Low" in hist else float(close.min())
    return {
        "current_price": safe_round(latest, 2),
        "previous_close": safe_round(prev, 2),
        "daily_change_pct": chg,
        "fifty_two_week_high": safe_round(high_52, 2),
        "fifty_two_week_low": safe_round(low_52, 2),
        "volume": vol,
        "avg_volume": safe_round(avg_vol, 0),
    }


def _fetch_quote_sync(ticker: str) -> dict[str, Any]:
    t = yf.Ticker(ticker)
    info: dict[str, Any] = {}
    try:
        info = t.info or {}
    except Exception as exc:  # noqa: BLE001
        logger.info("yfinance info unavailable for %s (%s); using history fallback", ticker, exc)

    fast: dict[str, Any] = {}
    if not info:
        try:
            fast = dict(t.fast_info)
        except Exception:  # noqa: BLE001
            fast = {}

    current_price = safe_float(info.get("currentPrice")) or safe_float(info.get("regularMarketPrice")) or safe_float(fast.get("last_price"))
    prev_close = safe_float(info.get("previousClose")) or safe_float(fast.get("previous_close"))
    chart_fb: dict[str, Any] = {}
    if current_price is None:
        chart_fb = _fetch_chart_fallback_sync(ticker)
        current_price = chart_fb.get("current_price")
        prev_close = prev_close or chart_fb.get("previous_close")

    change_pct = None
    if current_price is not None and prev_close and prev_close > 0:
        change_pct = round(((current_price - prev_close) / prev_close) * 100.0, 2)

    return {
        "ticker": ticker,
        "company_name": info.get("longName") or info.get("shortName") or ticker,
        "exchange": info.get("exchange"),
        "currency": info.get("currency", "USD"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "website": info.get("website"),
        "employees": info.get("fullTimeEmployees"),
        "business_summary": (info.get("longBusinessSummary") or "")[:1200],
        "current_price": safe_round(current_price, 2),
        "previous_close": safe_round(prev_close, 2),
        "daily_change_pct": change_pct if change_pct is not None else chart_fb.get("daily_change_pct"),
        "market_cap": safe_float(info.get("marketCap")) or safe_float(fast.get("market_cap")),
        "enterprise_value": safe_float(info.get("enterpriseValue")),
        "fifty_two_week_high": safe_round(info.get("fiftyTwoWeekHigh") or fast.get("year_high") or chart_fb.get("fifty_two_week_high"), 2),
        "fifty_two_week_low": safe_round(info.get("fiftyTwoWeekLow") or fast.get("year_low") or chart_fb.get("fifty_two_week_low"), 2),
        "volume": safe_float(info.get("volume") or fast.get("last_volume") or chart_fb.get("volume")),
        "avg_volume": safe_float(info.get("averageVolume") or chart_fb.get("avg_volume")),
        "beta": safe_round(info.get("beta"), 2),
        "dividend_yield": safe_round(safe_float(info.get("dividendYield")), 4),
        "analyst_target_mean": safe_round(info.get("targetMeanPrice"), 2),
        "analyst_target_high": safe_round(info.get("targetHighPrice"), 2),
        "analyst_target_low": safe_round(info.get("analyst_target_low") or info.get("targetLowPrice"), 2),
        "recommendation": info.get("recommendationKey"),
        "analyst_count": info.get("numberOfAnalystOpinions"),
        "trailing_eps": safe_round(info.get("trailingEps"), 2),
        "forward_eps": safe_round(info.get("forwardEps"), 2),
        "total_revenue": safe_float(info.get("totalRevenue")),
        "net_income": safe_float(info.get("netIncomeToCommon")),
        "total_debt": safe_float(info.get("totalDebt")),
        "total_cash": safe_float(info.get("totalCash")),
        "_used_chart_fallback": bool(chart_fb),
    }


async def market_quote_tool(args: TickerInput) -> ToolEnvelope:
    """Retrieve live market quote via yfinance info, falling back to Chart API + SEC EDGAR XBRL."""
    ticker = args.ticker.upper().strip()
    url = f"https://finance.yahoo.com/quote/{ticker}"
    try:
        data = await asyncio.to_thread(_fetch_quote_sync, ticker)
        used_fb = bool(data.pop("_used_chart_fallback", False))
        fb_reason = None
        source = "yfinance"
        conf = 0.90

        # Enrich missing fundamentals from SEC EDGAR XBRL when Yahoo info() is blocked on cloud IPs
        if data.get("market_cap") is None or data.get("total_revenue") is None:
            sec_snap = load_real_snapshot("sec_filing_extractor", ticker)
            if not sec_snap:
                try:
                    from tools.sec_edgar import SecExtractorInput, sec_filing_extractor

                    sec_env = await sec_filing_extractor(SecExtractorInput(ticker=ticker, extract_narrative=False))
                    sec_data = sec_env.data if sec_env.data else None
                except Exception:  # noqa: BLE001
                    sec_data = None
            else:
                sec_data = sec_snap.get("data")

            if sec_data:
                xbrl = sec_data.get("xbrl_metrics") or {}
                sh = safe_float((xbrl.get("shares_diluted") or {}).get("value"))
                px = safe_float(data.get("current_price"))
                if data.get("market_cap") is None and sh and px:
                    data["market_cap"] = round(sh * px, 2)
                if data.get("total_revenue") is None:
                    data["total_revenue"] = safe_float((xbrl.get("revenue") or {}).get("value"))
                if data.get("net_income") is None:
                    data["net_income"] = safe_float((xbrl.get("net_income") or {}).get("value"))
                if data.get("trailing_eps") is None:
                    data["trailing_eps"] = safe_round((xbrl.get("eps_diluted") or {}).get("value"), 2)
                if data.get("total_debt") is None:
                    data["total_debt"] = safe_float((xbrl.get("long_term_debt") or {}).get("value"))
                if data.get("total_cash") is None:
                    data["total_cash"] = safe_float((xbrl.get("cash_and_equivalents") or {}).get("value"))
                if data.get("company_name") == ticker and sec_data.get("company_name"):
                    data["company_name"] = sec_data["company_name"]
                if used_fb:
                    source = "yfinance Chart + SEC EDGAR XBRL"
                    fb_reason = "Yahoo quoteSummary blocked on cloud IP; enriched live price with SEC EDGAR XBRL."
                    conf = 0.88

        if data.get("current_price") is None and data.get("market_cap") is None:
            raise ValueError(f"Empty quote payload returned for {ticker}")
        ts = utc_now_iso()
        save_real_snapshot("market_quote_tool", ticker, data, source, url, ts, conf)
        return ToolEnvelope(
            tool_name="market_quote_tool",
            data=data,
            source=source,
            source_url=url,
            timestamp_utc=ts,
            confidence=conf,
            fallback_used=used_fb,
            fallback_reason=fb_reason,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("market_quote_tool failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("market_quote_tool", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="market_quote_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.68,
                fallback_used=True,
                fallback_reason=f"yfinance live quote failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="market_quote_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"market_quote_tool failed: {exc}"],
        )


def _fetch_statements_sync(ticker: str) -> dict[str, Any]:
    t = yf.Ticker(ticker)
    income = _df_to_records(t.income_stmt, max_cols=4)
    balance = _df_to_records(t.balance_sheet, max_cols=4)
    cashflow = _df_to_records(t.cashflow, max_cols=4)

    # Extract concise summary table of key multi-year metrics
    annual_summary: list[dict[str, Any]] = []
    for period in sorted(income.keys(), reverse=True)[:4]:
        inc = income.get(period, {})
        bal = balance.get(period, {})
        cf = cashflow.get(period, {})
        rev = inc.get("Total Revenue") or inc.get("Operating Revenue")
        ni = inc.get("Net Income") or inc.get("Net Income Common Stockholders")
        op_inc = inc.get("Operating Income") or inc.get("EBIT")
        ebitda = inc.get("EBITDA") or inc.get("Normalized EBITDA")
        eps = inc.get("Diluted EPS") or inc.get("Basic EPS")
        ocf = cf.get("Operating Cash Flow")
        fcf = cf.get("Free Cash Flow")
        capex = cf.get("Capital Expenditure")
        if fcf is None and ocf is not None and capex is not None:
            fcf = round(ocf + capex, 2) if capex < 0 else round(ocf - capex, 2)
        annual_summary.append(
            {
                "period_end": period,
                "revenue": rev,
                "operating_income": op_inc,
                "ebitda": ebitda,
                "net_income": ni,
                "eps_diluted": eps,
                "total_assets": bal.get("Total Assets"),
                "total_debt": bal.get("Total Debt") or bal.get("Long Term Debt"),
                "cash": bal.get("Cash And Cash Equivalents") or bal.get("Cash Cash Equivalents And Short Term Investments"),
                "equity": bal.get("Stockholders Equity") or bal.get("Total Equity Gross Minority Interest"),
                "operating_cash_flow": ocf,
                "free_cash_flow": fcf,
            }
        )

    # YoY revenue and net income growth
    yoy: dict[str, float | None] = {"revenue_growth_pct": None, "net_income_growth_pct": None}
    if len(annual_summary) >= 2:
        r0, r1 = annual_summary[0].get("revenue"), annual_summary[1].get("revenue")
        n0, n1 = annual_summary[0].get("net_income"), annual_summary[1].get("net_income")
        if r0 is not None and r1 and abs(r1) > 0:
            yoy["revenue_growth_pct"] = round(((r0 - r1) / abs(r1)) * 100.0, 2)
        if n0 is not None and n1 and abs(n1) > 0:
            yoy["net_income_growth_pct"] = round(((n0 - n1) / abs(n1)) * 100.0, 2)

    return {
        "ticker": ticker,
        "annual_summary": annual_summary,
        "yoy_growth": yoy,
        "income_statement": income,
        "balance_sheet": balance,
        "cash_flow": cashflow,
    }


async def financial_statements_tool(args: TickerInput) -> ToolEnvelope:
    """Fetch multi-year income statement, balance sheet, and cash flow statements."""
    ticker = args.ticker.upper().strip()
    url = f"https://finance.yahoo.com/quote/{ticker}/financials"
    try:
        data = await asyncio.to_thread(_fetch_statements_sync, ticker)
        if not data.get("annual_summary"):
            raise ValueError(f"No annual financial statements found for {ticker}")
        ts = utc_now_iso()
        save_real_snapshot("financial_statements_tool", ticker, data, "yfinance", url, ts, 0.89)
        return ToolEnvelope(
            tool_name="financial_statements_tool",
            data=data,
            source="yfinance",
            source_url=url,
            timestamp_utc=ts,
            confidence=0.89,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("financial_statements_tool failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("financial_statements_tool", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="financial_statements_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.68,
                fallback_used=True,
                fallback_reason=f"yfinance statements failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="financial_statements_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"financial_statements_tool failed: {exc}"],
        )


def _fetch_ratios_sync(ticker: str) -> dict[str, Any]:
    t = yf.Ticker(ticker)
    info: dict[str, Any] = {}
    try:
        info = t.info or {}
    except Exception as exc:  # noqa: BLE001
        logger.info("yfinance info unavailable for ratios on %s: %s", ticker, exc)
    mcap = safe_float(info.get("marketCap"))
    fcf = safe_float(info.get("freeCashflow"))
    fcf_yield = round((fcf / mcap) * 100.0, 2) if (fcf is not None and mcap and mcap > 0) else None
    debt_to_equity_raw = safe_float(info.get("debtToEquity"))
    dte_ratio = round(debt_to_equity_raw / 100.0, 2) if debt_to_equity_raw is not None else None

    def pct(key: str) -> float | None:
        v = safe_float(info.get(key))
        return round(v * 100.0, 2) if v is not None else None

    return {
        "ticker": ticker,
        "trailing_pe": safe_round(info.get("trailingPE"), 2),
        "forward_pe": safe_round(info.get("forwardPE"), 2),
        "peg_ratio": safe_round(info.get("pegRatio"), 2),
        "price_to_book": safe_round(info.get("priceToBook"), 2),
        "price_to_sales": safe_round(info.get("priceToSalesTrailing12Months"), 2),
        "ev_to_ebitda": safe_round(info.get("enterpriseToEbitda"), 2),
        "ev_to_revenue": safe_round(info.get("enterpriseToRevenue"), 2),
        "gross_margin_pct": pct("grossMargins"),
        "operating_margin_pct": pct("operatingMargins"),
        "net_margin_pct": pct("profitMargins"),
        "ebitda_margin_pct": pct("ebitdaMargins"),
        "roe_pct": pct("returnOnEquity"),
        "roa_pct": pct("returnOnAssets"),
        "revenue_growth_pct": pct("revenueGrowth"),
        "earnings_growth_pct": pct("earningsGrowth"),
        "debt_to_equity": dte_ratio,
        "current_ratio": safe_round(info.get("currentRatio"), 2),
        "quick_ratio": safe_round(info.get("quickRatio"), 2),
        "free_cash_flow": fcf,
        "fcf_yield_pct": fcf_yield,
        "market_cap": mcap,
        "total_revenue": safe_float(info.get("totalRevenue")),
        "net_income": safe_float(info.get("netIncomeToCommon")),
        "eps_diluted": safe_round(info.get("trailingEps"), 2),
    }


def _compute_ratios_from_sec_and_price(ticker: str, price: float | None, xbrl: dict[str, Any]) -> dict[str, Any]:
    """Compute real valuation & profitability ratios from SEC EDGAR XBRL + live price."""
    def gv(k: str) -> float | None:
        return safe_float((xbrl.get(k) or {}).get("value"))

    rev = gv("revenue")
    ni = gv("net_income")
    op_inc = gv("operating_income")
    gp = gv("gross_profit")
    eps = gv("eps_diluted")
    eq = gv("stockholders_equity")
    assets = gv("total_assets")
    debt = gv("long_term_debt") or 0.0
    cash = gv("cash_and_equivalents") or 0.0
    ca = gv("current_assets")
    cl = gv("current_liabilities")
    ocf = gv("operating_cash_flow")
    capex = gv("capex")
    da = gv("depreciation_amortization") or 0.0
    shares = gv("shares_diluted")

    mcap = (price * shares) if (price and shares) else None
    ev = (mcap + debt - cash) if mcap else None
    ebitda = (op_inc + da) if (op_inc is not None and da) else op_inc
    fcf = (ocf - abs(capex)) if (ocf is not None and capex is not None) else ocf

    def div_pct(num: float | None, den: float | None) -> float | None:
        return round((num / den) * 100.0, 2) if (num is not None and den and abs(den) > 0) else None

    def div_x(num: float | None, den: float | None) -> float | None:
        return round(num / den, 2) if (num is not None and den and abs(den) > 0) else None

    return {
        "ticker": ticker,
        "trailing_pe": div_x(price, eps) if (eps and eps > 0) else None,
        "forward_pe": None,
        "peg_ratio": None,
        "price_to_book": div_x(mcap, eq) if (eq and eq > 0) else None,
        "price_to_sales": div_x(mcap, rev),
        "ev_to_ebitda": div_x(ev, ebitda) if (ebitda and ebitda > 0) else None,
        "ev_to_revenue": div_x(ev, rev),
        "gross_margin_pct": div_pct(gp, rev),
        "operating_margin_pct": div_pct(op_inc, rev),
        "net_margin_pct": div_pct(ni, rev),
        "ebitda_margin_pct": div_pct(ebitda, rev),
        "roe_pct": div_pct(ni, eq) if (eq and eq > 0) else None,
        "roa_pct": div_pct(ni, assets),
        "revenue_growth_pct": None,
        "earnings_growth_pct": None,
        "debt_to_equity": div_x(debt, eq) if (eq and eq > 0) else None,
        "current_ratio": div_x(ca, cl),
        "quick_ratio": None,
        "free_cash_flow": round(fcf, 2) if fcf is not None else None,
        "fcf_yield_pct": div_pct(fcf, mcap),
        "market_cap": round(mcap, 2) if mcap else None,
        "total_revenue": rev,
        "net_income": ni,
        "eps_diluted": safe_round(eps, 2),
    }


async def valuation_ratios_tool(args: TickerInput) -> ToolEnvelope:
    """Calculate and retrieve P/E, EV/EBITDA, P/B, ROE, margins, leverage, and FCF yield."""
    ticker = args.ticker.upper().strip()
    url = f"https://finance.yahoo.com/quote/{ticker}/key-statistics"
    try:
        data = await asyncio.to_thread(_fetch_ratios_sync, ticker)
        source = "yfinance"
        used_fb = False
        fb_reason = None
        conf = 0.88

        if data.get("market_cap") is None and data.get("trailing_pe") is None:
            # Compute directly from live Chart price + SEC EDGAR XBRL
            chart_fb = await asyncio.to_thread(_fetch_chart_fallback_sync, ticker)
            price = chart_fb.get("current_price")
            sec_snap = load_real_snapshot("sec_filing_extractor", ticker)
            if not sec_snap:
                from tools.sec_edgar import SecExtractorInput, sec_filing_extractor

                sec_env = await sec_filing_extractor(SecExtractorInput(ticker=ticker, extract_narrative=False))
                sec_data = sec_env.data if sec_env.data else None
            else:
                sec_data = sec_snap.get("data")

            if sec_data and (sec_data.get("xbrl_metrics") or {}):
                data = _compute_ratios_from_sec_and_price(ticker, price, sec_data["xbrl_metrics"])
                source = "SEC EDGAR XBRL + yfinance Chart"
                used_fb = True
                fb_reason = "Yahoo quoteSummary unavailable on cloud IP; computed ratios from audited SEC XBRL + live price."
                conf = 0.90
            else:
                raise ValueError(f"Valuation ratios unavailable for {ticker}")

        ts = utc_now_iso()
        save_real_snapshot("valuation_ratios_tool", ticker, data, source, url, ts, conf)
        return ToolEnvelope(
            tool_name="valuation_ratios_tool",
            data=data,
            source=source,
            source_url=url,
            timestamp_utc=ts,
            confidence=conf,
            fallback_used=used_fb,
            fallback_reason=fb_reason,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("valuation_ratios_tool failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("valuation_ratios_tool", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="valuation_ratios_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.68,
                fallback_used=True,
                fallback_reason=f"yfinance ratios failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="valuation_ratios_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"valuation_ratios_tool failed: {exc}"],
        )
