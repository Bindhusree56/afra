"""Financial news (RSS / Finnhub / NewsAPI), web search (DDG / Tavily), and earnings transcript parser."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import quote_plus

import feedparser
import httpx
from pydantic import BaseModel, Field

from agent.config import get_settings
from agent.schemas import ToolEnvelope
from tools.common import (
    http_get_with_backoff,
    load_real_snapshot,
    normalize_timestamp_utc,
    save_real_snapshot,
    utc_now_iso,
)

logger = logging.getLogger("afra.tools.news_research")

POSITIVE_WORDS = {
    "beat", "beats", "surge", "surges", "growth", "record", "upgrade", "bullish",
    "raised", "strong", "expand", "expansion", "outperform", "profit", "accelerat",
    "rally", "demand", "innovat", "momentum", "guidance raised", "upside",
}
NEGATIVE_WORDS = {
    "miss", "misses", "drop", "drops", "plunge", "downgrade", "bearish", "lawsuit",
    "probe", "investigation", "antitrust", "tariff", "delay", "weak", "decline",
    "cut", "warning", "risk", "layoff", "loss", "headwind", "slowdown", "downturn",
}


def _score_sentiment(text: str) -> dict[str, Any]:
    lower = text.lower()
    pos = sum(1 for w in POSITIVE_WORDS if w in lower)
    neg = sum(1 for w in NEGATIVE_WORDS if w in lower)
    total = pos + neg
    score = round((pos - neg) / total, 2) if total > 0 else 0.0
    label = "positive" if score > 0.15 else ("negative" if score < -0.15 else "neutral")
    return {"label": label, "score": score, "positive_hits": pos, "negative_hits": neg}


class NewsInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    max_items: int = Field(default=8, ge=1, le=20)


class WebSearchInput(BaseModel):
    query: str = Field(..., min_length=2, max_length=200)
    max_results: int = Field(default=6, ge=1, le=12)


class TranscriptInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=15)
    transcript_text: str = Field(default="", description="Optional raw earnings call transcript text")


async def _fetch_google_news_rss(ticker: str, max_items: int) -> list[dict[str, Any]]:
    query = quote_plus(f"{ticker} stock earnings financial")
    rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
    resp = await http_get_with_backoff(rss_url, timeout=14.0, max_retries=1)
    parsed = feedparser.parse(resp.text)
    articles: list[dict[str, Any]] = []
    for entry in parsed.entries[:max_items]:
        title = str(entry.get("title", "")).strip()
        summary = re.sub(r"<[^>]+>", " ", str(entry.get("summary", ""))).strip()
        pub_raw = entry.get("published") or entry.get("updated")
        source_obj = entry.get("source")
        publisher = source_obj.get("title") if isinstance(source_obj, dict) else "Google News"
        sent = _score_sentiment(f"{title} {summary}")
        articles.append(
            {
                "title": title,
                "publisher": publisher or "Google News",
                "url": entry.get("link"),
                "published_utc": normalize_timestamp_utc(pub_raw),
                "summary": summary[:280],
                "sentiment": sent["label"],
                "sentiment_score": sent["score"],
            }
        )
    return articles


async def financial_news_tool(args: NewsInput) -> ToolEnvelope:
    """Fetch recent company news with UTC timestamps via Finnhub/NewsAPI/Google News RSS."""
    ticker = args.ticker.upper().strip()
    settings = get_settings()
    articles: list[dict[str, Any]] = []
    source_name = "Google News RSS"
    source_url = f"https://news.google.com/search?q={quote_plus(ticker + ' stock')}"
    errors: list[str] = []

    # 1. Optional Finnhub
    if settings.finnhub_api_key:
        try:
            from datetime import date, timedelta

            today = date.today()
            start = (today - timedelta(days=30)).isoformat()
            url = "https://finnhub.io/api/v1/company-news"
            resp = await http_get_with_backoff(
                url,
                params={"symbol": ticker, "from": start, "to": today.isoformat(), "token": settings.finnhub_api_key},
                timeout=12.0,
            )
            items = resp.json()
            if isinstance(items, list) and items:
                for it in items[: args.max_items]:
                    title = str(it.get("headline", ""))
                    summary = str(it.get("summary", ""))
                    sent = _score_sentiment(f"{title} {summary}")
                    articles.append(
                        {
                            "title": title,
                            "publisher": it.get("source", "Finnhub"),
                            "url": it.get("url"),
                            "published_utc": normalize_timestamp_utc(it.get("datetime")),
                            "summary": summary[:280],
                            "sentiment": sent["label"],
                            "sentiment_score": sent["score"],
                        }
                    )
                source_name = "Finnhub"
                source_url = url
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Finnhub failed: {exc}")

    # 2. Optional NewsAPI
    if not articles and settings.news_api_key:
        try:
            url = "https://newsapi.org/v2/everything"
            resp = await http_get_with_backoff(
                url,
                params={
                    "q": f"{ticker} stock OR earnings",
                    "sortBy": "publishedAt",
                    "pageSize": args.max_items,
                    "language": "en",
                    "apiKey": settings.news_api_key,
                },
                timeout=12.0,
            )
            payload = resp.json()
            for it in payload.get("articles", [])[: args.max_items]:
                title = str(it.get("title", ""))
                summary = str(it.get("description", "") or "")
                sent = _score_sentiment(f"{title} {summary}")
                articles.append(
                    {
                        "title": title,
                        "publisher": (it.get("source") or {}).get("name", "NewsAPI"),
                        "url": it.get("url"),
                        "published_utc": normalize_timestamp_utc(it.get("publishedAt")),
                        "summary": summary[:280],
                        "sentiment": sent["label"],
                        "sentiment_score": sent["score"],
                    }
                )
            if articles:
                source_name = "NewsAPI"
                source_url = url
        except Exception as exc:  # noqa: BLE001
            errors.append(f"NewsAPI failed: {exc}")

    # 3. Free Google News RSS fallback (no key required)
    if not articles:
        try:
            articles = await _fetch_google_news_rss(ticker, args.max_items)
            source_name = "Google News RSS"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Google News RSS failed: {exc}")

    if articles:
        avg_sent = round(sum(a["sentiment_score"] for a in articles) / len(articles), 2)
        sent_label = "positive" if avg_sent > 0.1 else ("negative" if avg_sent < -0.1 else "neutral")
        data = {
            "ticker": ticker,
            "articles": articles,
            "article_count": len(articles),
            "aggregate_sentiment": sent_label,
            "aggregate_sentiment_score": avg_sent,
        }
        ts = utc_now_iso()
        save_real_snapshot("financial_news_tool", ticker, data, source_name, source_url, ts, 0.78)
        return ToolEnvelope(
            tool_name="financial_news_tool",
            data=data,
            source=source_name,
            source_url=source_url,
            timestamp_utc=ts,
            confidence=0.78,
            fallback_used=bool(errors),
            fallback_reason="; ".join(errors) if errors else None,
            errors=errors,
        )

    cached = load_real_snapshot("financial_news_tool", ticker)
    if cached:
        return ToolEnvelope(
            tool_name="financial_news_tool",
            data=cached["data"],
            source=f"sqlite_cache_fallback({cached['source']})",
            source_url=cached.get("source_url"),
            timestamp_utc=cached["timestamp_utc"],
            confidence=0.58,
            fallback_used=True,
            fallback_reason=f"Live news feeds failed: {'; '.join(errors)}",
            errors=errors,
        )
    return ToolEnvelope(
        tool_name="financial_news_tool",
        data={},
        source=source_name,
        confidence=0.0,
        errors=errors or ["No news articles retrieved"],
    )


def _ddg_search_sync(query: str, max_results: int) -> list[dict[str, Any]]:
    try:
        from duckduckgo_search import DDGS
    except ImportError:
        from ddgs import DDGS  # type: ignore[import-not-found]
    with DDGS() as ddgs:
        raw = list(ddgs.text(query, max_results=max_results))
    return [
        {
            "title": str(r.get("title", "")),
            "url": r.get("href") or r.get("url"),
            "snippet": str(r.get("body") or r.get("snippet") or "")[:360],
            "timestamp_utc": utc_now_iso(),
        }
        for r in raw
    ]


async def web_search_tool(args: WebSearchInput) -> ToolEnvelope:
    """Live web search using Tavily (if key set) or DuckDuckGo."""
    settings = get_settings()
    errors: list[str] = []

    if settings.tavily_api_key:
        try:
            async with httpx.AsyncClient(timeout=14.0) as client:
                resp = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": settings.tavily_api_key,
                        "query": args.query,
                        "max_results": args.max_results,
                        "search_depth": "basic",
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
                results = [
                    {
                        "title": str(r.get("title", "")),
                        "url": r.get("url"),
                        "snippet": str(r.get("content", ""))[:360],
                        "timestamp_utc": utc_now_iso(),
                    }
                    for r in payload.get("results", [])
                ]
                if results:
                    return ToolEnvelope(
                        tool_name="web_search_tool",
                        data={"query": args.query, "results": results, "result_count": len(results)},
                        source="Tavily Search",
                        source_url="https://api.tavily.com",
                        timestamp_utc=utc_now_iso(),
                        confidence=0.82,
                    )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Tavily failed: {exc}")

    try:
        results = await asyncio.to_thread(_ddg_search_sync, args.query, args.max_results)
        if results:
            return ToolEnvelope(
                tool_name="web_search_tool",
                data={"query": args.query, "results": results, "result_count": len(results)},
                source="DuckDuckGo Search",
                source_url=f"https://duckduckgo.com/?q={quote_plus(args.query)}",
                timestamp_utc=utc_now_iso(),
                confidence=0.72,
                fallback_used=bool(errors),
                fallback_reason="; ".join(errors) if errors else None,
                errors=errors,
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"DuckDuckGo failed: {exc}")

    # Graceful RSS fallback for search queries when DDG blocks/rate-limits
    try:
        rss_url = f"https://news.google.com/rss/search?q={quote_plus(args.query)}&hl=en-US&gl=US&ceid=US:en"
        resp = await http_get_with_backoff(rss_url, timeout=12.0, max_retries=1)
        parsed = feedparser.parse(resp.text)
        results = [
            {
                "title": str(e.get("title", "")),
                "url": e.get("link"),
                "snippet": re.sub(r"<[^>]+>", " ", str(e.get("summary", "")))[:300],
                "timestamp_utc": normalize_timestamp_utc(e.get("published")),
            }
            for e in parsed.entries[: args.max_results]
        ]
        if results:
            return ToolEnvelope(
                tool_name="web_search_tool",
                data={"query": args.query, "results": results, "result_count": len(results)},
                source="Google News RSS (Search Fallback)",
                source_url=rss_url,
                timestamp_utc=utc_now_iso(),
                confidence=0.66,
                fallback_used=True,
                fallback_reason=f"Primary web search unavailable: {'; '.join(errors)}",
                errors=errors,
            )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"RSS search fallback failed: {exc}")

    return ToolEnvelope(
        tool_name="web_search_tool",
        data={},
        source="web_search",
        confidence=0.0,
        errors=errors,
    )


def _extract_guidance_lines(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text))
    keywords = ("guidance", "outlook", "expect", "forecast", "quarter", "margin", "revenue", "ai", "capex", "headwind", "demand")
    picked = [s.strip() for s in sentences if len(s.strip()) > 35 and any(k in s.lower() for k in keywords)]
    return picked[:8]


async def earnings_transcript_tool(args: TranscriptInput) -> ToolEnvelope:
    """Parse user-provided earnings transcript or retrieve live earnings commentary via search/RSS."""
    ticker = args.ticker.upper().strip()
    if args.transcript_text and args.transcript_text.strip():
        raw_text = args.transcript_text.strip()
        highlights = _extract_guidance_lines(raw_text)
        sentiment = _score_sentiment(raw_text)
        data = {
            "ticker": ticker,
            "mode": "user_provided_transcript",
            "word_count": len(raw_text.split()),
            "management_sentiment": sentiment["label"],
            "sentiment_score": sentiment["score"],
            "guidance_highlights": highlights,
            "excerpt": raw_text[:1200],
        }
        ts = utc_now_iso()
        save_real_snapshot("earnings_transcript_tool", ticker, data, "Official Earnings Transcript", None, ts, 0.94)
        return ToolEnvelope(
            tool_name="earnings_transcript_tool",
            data=data,
            source="Official Earnings Transcript",
            timestamp_utc=ts,
            confidence=0.94,
        )

    # Otherwise gather live earnings call / guidance commentary from RSS & search
    search_env = await web_search_tool(
        WebSearchInput(query=f"{ticker} latest earnings call transcript guidance CEO CFO commentary", max_results=6)
    )
    items = search_env.data.get("results", []) if search_env.data else []
    if not items:
        return ToolEnvelope(
            tool_name="earnings_transcript_tool",
            data={},
            source="Earnings Commentary Search",
            confidence=0.0,
            errors=search_env.errors or [f"No earnings commentary retrieved for {ticker}"],
        )

    combined = " ".join(f"{r.get('title', '')}. {r.get('snippet', '')}" for r in items)
    sentiment = _score_sentiment(combined)
    highlights = [f"{r.get('title', '')}: {r.get('snippet', '')}"[:240] for r in items[:5]]
    data = {
        "ticker": ticker,
        "mode": "public_earnings_commentary",
        "source_articles_count": len(items),
        "management_sentiment": sentiment["label"],
        "sentiment_score": sentiment["score"],
        "guidance_highlights": highlights,
        "sources": [{"title": r.get("title"), "url": r.get("url")} for r in items[:5]],
    }
    ts = utc_now_iso()
    save_real_snapshot(
        "earnings_transcript_tool", ticker, data, f"Earnings Call Coverage ({search_env.source})", search_env.source_url, ts, 0.74
    )
    return ToolEnvelope(
        tool_name="earnings_transcript_tool",
        data=data,
        source=f"Earnings Call Coverage ({search_env.source})",
        source_url=search_env.source_url,
        timestamp_utc=ts,
        confidence=0.74,
        fallback_used=search_env.fallback_used,
        fallback_reason=search_env.fallback_reason,
    )
