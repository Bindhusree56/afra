"""Technical indicators, peer benchmarking, and macro/sector ETF comparison tools."""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

import numpy as np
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

logger = logging.getLogger("afra.tools.technical_macro")

SECTOR_ETF_MAP: dict[str, str] = {
    "Technology": "XLK",
    "Semiconductors": "SMH",
    "Communication Services": "XLC",
    "Consumer Cyclical": "XLY",
    "Consumer Defensive": "XLP",
    "Financial Services": "XLF",
    "Healthcare": "XLV",
    "Energy": "XLE",
    "Industrials": "XLI",
    "Utilities": "XLU",
    "Real Estate": "XLRE",
    "Basic Materials": "XLB",
}


class TechnicalInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    period: str = Field(default="1y", pattern="^(3mo|6mo|1y|2y)$")


class PeerInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    peers: list[str] = Field(default_factory=list, description="2-3 industry peer ticker symbols")


class MacroInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)


def _compute_rsi(close: np.ndarray, period: int = 14) -> float | None:
    if len(close) < period + 1:
        return None
    deltas = np.diff(close)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[-period:]))
    avg_loss = float(np.mean(losses[-period:]))
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def _fetch_technical_sync(ticker: str, period: str) -> dict[str, Any]:
    hist = yf.Ticker(ticker).history(period=period, interval="1d")
    if hist is None or hist.empty:
        raise ValueError(f"No historical OHLCV data for {ticker}")
    close = hist["Close"].dropna().to_numpy(dtype=float)
    dates = [normalize_timestamp_utc(d)[:10] for d in hist.dropna(subset=["Close"]).index]

    latest = float(close[-1])
    sma_50 = float(np.mean(close[-50:])) if len(close) >= 50 else float(np.mean(close))
    sma_200 = float(np.mean(close[-200:])) if len(close) >= 200 else float(np.mean(close))
    rsi_14 = _compute_rsi(close, 14)

    returns = np.diff(close) / close[:-1] if len(close) > 1 else np.array([0.0])
    ann_vol = float(np.std(returns) * math.sqrt(252) * 100.0)

    running_max = np.maximum.accumulate(close)
    drawdowns = (close - running_max) / running_max
    max_dd_pct = float(np.min(drawdowns) * 100.0)
    current_dd_pct = float(drawdowns[-1] * 100.0)

    def ret_n(days: int) -> float | None:
        if len(close) > days and close[-days - 1] > 0:
            return round(((latest - close[-days - 1]) / close[-days - 1]) * 100.0, 2)
        return None

    trend = "bullish" if latest > sma_50 >= sma_200 else ("bearish" if latest < sma_50 < sma_200 else "neutral")

    # Downsample to ~60 points for crisp, lightweight Recharts plots
    step = max(1, len(close) // 60)
    series = []
    for i in range(0, len(close), step):
        s50 = float(np.mean(close[max(0, i - 49) : i + 1])) if i >= 5 else None
        series.append(
            {
                "date": dates[i],
                "close": round(float(close[i]), 2),
                "sma50": round(s50, 2) if s50 is not None else None,
            }
        )
    if series and series[-1]["date"] != dates[-1]:
        series.append({"date": dates[-1], "close": round(latest, 2), "sma50": round(sma_50, 2)})

    return {
        "ticker": ticker,
        "period": period,
        "as_of_date": dates[-1],
        "latest_close": round(latest, 2),
        "sma_50": round(sma_50, 2),
        "sma_200": round(sma_200, 2),
        "price_vs_sma50_pct": round(((latest - sma_50) / sma_50) * 100.0, 2) if sma_50 else None,
        "price_vs_sma200_pct": round(((latest - sma_200) / sma_200) * 100.0, 2) if sma_200 else None,
        "rsi_14": rsi_14,
        "annualized_volatility_pct": round(ann_vol, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "current_drawdown_pct": round(current_dd_pct, 2),
        "return_1m_pct": ret_n(21),
        "return_3m_pct": ret_n(63),
        "return_6m_pct": ret_n(126),
        "return_1y_pct": round(((latest - close[0]) / close[0]) * 100.0, 2) if close[0] > 0 else None,
        "trend_signal": trend,
        "price_series": series,
    }


async def technical_summary_tool(args: TechnicalInput) -> ToolEnvelope:
    """Compute SMA 50/200, RSI-14, volatility, drawdown, and return series."""
    ticker = args.ticker.upper().strip()
    url = f"https://finance.yahoo.com/quote/{ticker}/history"
    try:
        data = await asyncio.to_thread(_fetch_technical_sync, ticker, args.period)
        ts = utc_now_iso()
        save_real_snapshot("technical_summary_tool", ticker, data, "yfinance", url, ts, 0.91)
        return ToolEnvelope(
            tool_name="technical_summary_tool",
            data=data,
            source="yfinance",
            source_url=url,
            timestamp_utc=ts,
            confidence=0.91,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("technical_summary_tool failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("technical_summary_tool", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="technical_summary_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.7,
                fallback_used=True,
                fallback_reason=f"yfinance history failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="technical_summary_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"technical_summary_tool failed: {exc}"],
        )


def _fetch_peer_snapshot_sync(sym: str) -> dict[str, Any]:
    info: dict[str, Any] = {}
    try:
        info = yf.Ticker(sym).info or {}
    except Exception:  # noqa: BLE001
        info = {}

    def pct(key: str) -> float | None:
        v = safe_float(info.get(key))
        return round(v * 100.0, 2) if v is not None else None

    dte = safe_float(info.get("debtToEquity"))
    price = safe_round(info.get("currentPrice") or info.get("regularMarketPrice"), 2)
    ret_1y = None
    if price is None:
        try:
            hist = yf.Ticker(sym).history(period="1y", interval="1d")
            if hist is not None and not hist.empty:
                close = hist["Close"].dropna().to_numpy(dtype=float)
                price = round(float(close[-1]), 2)
                if close[0] > 0:
                    ret_1y = round(((float(close[-1]) - float(close[0])) / float(close[0])) * 100.0, 2)
        except Exception:  # noqa: BLE001
            pass

    return {
        "ticker": sym,
        "name": info.get("shortName") or sym,
        "sector": info.get("sector"),
        "price": price,
        "market_cap": safe_float(info.get("marketCap")),
        "trailing_pe": safe_round(info.get("trailingPE"), 2),
        "forward_pe": safe_round(info.get("forwardPE"), 2),
        "ev_to_ebitda": safe_round(info.get("enterpriseToEbitda"), 2),
        "price_to_book": safe_round(info.get("priceToBook"), 2),
        "roe_pct": pct("returnOnEquity"),
        "net_margin_pct": pct("profitMargins"),
        "operating_margin_pct": pct("operatingMargins"),
        "revenue_growth_pct": pct("revenueGrowth"),
        "debt_to_equity": round(dte / 100.0, 2) if dte is not None else None,
        "beta": safe_round(info.get("beta"), 2),
        "return_1y_pct": ret_1y,
    }


async def peer_comparison_tool(args: PeerInput) -> ToolEnvelope:
    """Compare target ticker against 2-3 real industry peers (Chart API + SEC XBRL cloud fallback)."""
    target = args.ticker.upper().strip()
    peer_list = [p.upper().strip() for p in args.peers if p.strip() and p.upper().strip() != target][:3]
    if not peer_list:
        peer_list = ["MSFT", "GOOGL", "AMZN"] if target != "MSFT" else ["AAPL", "GOOGL", "AMZN"]
    symbols = [target] + peer_list
    try:
        rows = await asyncio.gather(*(asyncio.to_thread(_fetch_peer_snapshot_sync, s) for s in symbols))
        used_fb = False
        # Enrich any peer missing fundamentals from SEC EDGAR XBRL when Yahoo info() is blocked
        for row in rows:
            if row.get("market_cap") is None or row.get("trailing_pe") is None:
                try:
                    from tools.market_data import _compute_ratios_from_sec_and_price
                    from tools.sec_edgar import SecExtractorInput, sec_filing_extractor

                    sec_env = await sec_filing_extractor(SecExtractorInput(ticker=row["ticker"], extract_narrative=False))
                    xbrl = (sec_env.data or {}).get("xbrl_metrics") or {}
                    if xbrl:
                        computed = _compute_ratios_from_sec_and_price(row["ticker"], row.get("price"), xbrl)
                        for k in ("market_cap", "trailing_pe", "ev_to_ebitda", "price_to_book", "roe_pct", "net_margin_pct", "operating_margin_pct", "debt_to_equity"):
                            if row.get(k) is None and computed.get(k) is not None:
                                row[k] = computed[k]
                        used_fb = True
                except Exception:  # noqa: BLE001
                    continue

        valid_rows = [r for r in rows if r.get("market_cap") is not None or r.get("price") is not None]
        if len(valid_rows) < 2:
            raise ValueError(f"Insufficient peer metrics retrieved for {symbols}")

        peer_only = [r for r in valid_rows if r["ticker"] != target]

        def median_key(key: str) -> float | None:
            vals = [float(r[key]) for r in peer_only if r.get(key) is not None]
            return round(float(np.median(vals)), 2) if vals else None

        data = {
            "target": target,
            "peers": valid_rows,
            "peer_medians": {
                "trailing_pe": median_key("trailing_pe"),
                "ev_to_ebitda": median_key("ev_to_ebitda"),
                "roe_pct": median_key("roe_pct"),
                "net_margin_pct": median_key("net_margin_pct"),
                "revenue_growth_pct": median_key("revenue_growth_pct"),
            },
        }
        ts = utc_now_iso()
        url = f"https://finance.yahoo.com/quote/{target}/compare"
        source = "SEC EDGAR XBRL + yfinance Chart" if used_fb else "yfinance"
        save_real_snapshot("peer_comparison_tool", target, data, source, url, ts, 0.87)
        return ToolEnvelope(
            tool_name="peer_comparison_tool",
            data=data,
            source=source,
            source_url=url,
            timestamp_utc=ts,
            confidence=0.87,
            fallback_used=used_fb,
            fallback_reason="Yahoo quoteSummary blocked on cloud IP; enriched peers with SEC EDGAR XBRL." if used_fb else None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("peer_comparison_tool failed for %s: %s", target, exc)
        cached = load_real_snapshot("peer_comparison_tool", target)
        if cached:
            return ToolEnvelope(
                tool_name="peer_comparison_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.66,
                fallback_used=True,
                fallback_reason=f"Live peer comparison failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="peer_comparison_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"peer_comparison_tool failed: {exc}"],
        )


def _fetch_macro_sync(ticker: str) -> dict[str, Any]:
    info: dict[str, Any] = {}
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception:  # noqa: BLE001
        info = {}
    sector = info.get("sector") or "Technology"
    industry = info.get("industry") or ""
    if "Semiconductor" in industry:
        sector_etf = "SMH"
    elif ticker.endswith(".NS") or ticker.endswith(".BO"):
        sector_etf = "^NSEI"
    else:
        sector_etf = SECTOR_ETF_MAP.get(sector, "XLK")

    benchmarks = [
        ("target", ticker),
        ("sp500", "^GSPC"),
        ("nasdaq", "^IXIC"),
        ("sector_etf", sector_etf),
        ("vix", "^VIX"),
        ("us_10y_yield", "^TNX"),
    ]
    results: dict[str, Any] = {}
    for label, sym in benchmarks:
        try:
            hist = yf.Ticker(sym).history(period="1y", interval="1d")
            if hist is None or hist.empty:
                continue
            close = hist["Close"].dropna().to_numpy(dtype=float)
            latest = float(close[-1])
            ret_1y = ((latest - close[0]) / close[0]) * 100.0 if close[0] > 0 else 0.0
            ret_3m = ((latest - close[-63]) / close[-63]) * 100.0 if len(close) > 63 and close[-63] > 0 else None
            results[label] = {
                "symbol": sym,
                "latest": round(latest, 2),
                "return_3m_pct": round(float(ret_3m), 2) if ret_3m is not None else None,
                "return_1y_pct": round(float(ret_1y), 2),
            }
        except Exception:  # noqa: BLE001
            continue

    target_1y = (results.get("target") or {}).get("return_1y_pct")
    sp_1y = (results.get("sp500") or {}).get("return_1y_pct")
    sec_1y = (results.get("sector_etf") or {}).get("return_1y_pct")

    return {
        "ticker": ticker,
        "sector": sector,
        "sector_etf": sector_etf,
        "benchmarks": results,
        "alpha_vs_sp500_1y_pct": round(target_1y - sp_1y, 2) if (target_1y is not None and sp_1y is not None) else None,
        "alpha_vs_sector_1y_pct": round(target_1y - sec_1y, 2) if (target_1y is not None and sec_1y is not None) else None,
    }


async def macro_context_tool(args: MacroInput) -> ToolEnvelope:
    """Compare target performance vs S&P 500, NASDAQ, VIX, 10Y Treasury, and sector ETF."""
    ticker = args.ticker.upper().strip()
    try:
        data = await asyncio.to_thread(_fetch_macro_sync, ticker)
        if not data.get("benchmarks"):
            raise ValueError(f"No macro benchmarks available for {ticker}")
        ts = utc_now_iso()
        url = "https://finance.yahoo.com/markets/"
        save_real_snapshot("macro_context_tool", ticker, data, "yfinance", url, ts, 0.86)
        return ToolEnvelope(
            tool_name="macro_context_tool",
            data=data,
            source="yfinance",
            source_url=url,
            timestamp_utc=ts,
            confidence=0.86,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("macro_context_tool failed for %s: %s", ticker, exc)
        cached = load_real_snapshot("macro_context_tool", ticker)
        if cached:
            return ToolEnvelope(
                tool_name="macro_context_tool",
                data=cached["data"],
                source=f"sqlite_cache_fallback({cached['source']})",
                source_url=cached.get("source_url"),
                timestamp_utc=cached["timestamp_utc"],
                confidence=0.65,
                fallback_used=True,
                fallback_reason=f"Live macro context failed: {exc}",
                errors=[str(exc)],
            )
        return ToolEnvelope(
            tool_name="macro_context_tool",
            data={},
            source="yfinance",
            confidence=0.0,
            errors=[f"macro_context_tool failed: {exc}"],
        )
