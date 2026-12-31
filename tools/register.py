"""Wire all 11 real financial research tools into ToolRegistry."""

from __future__ import annotations

from agent.config import Settings, get_settings
from agent.tool_registry import ToolRegistry
from tools.market_data import (
    TickerInput,
    financial_statements_tool,
    market_quote_tool,
    valuation_ratios_tool,
)
from tools.news_research import (
    NewsInput,
    TranscriptInput,
    WebSearchInput,
    earnings_transcript_tool,
    financial_news_tool,
    web_search_tool,
)
from tools.sec_edgar import (
    SecExtractorInput,
    SecSearchInput,
    sec_edgar_search,
    sec_filing_extractor,
)
from tools.technical_macro import (
    MacroInput,
    PeerInput,
    TechnicalInput,
    macro_context_tool,
    peer_comparison_tool,
    technical_summary_tool,
)


def build_default_registry(settings: Settings | None = None) -> ToolRegistry:
    """Create and return a ToolRegistry containing all 11 financial research tools."""
    cfg = settings or get_settings()
    reg = ToolRegistry(
        default_timeout=cfg.agent_tool_timeout_seconds,
        default_retries=cfg.agent_tool_max_retries,
    )

    reg.register(
        name="sec_edgar_search",
        description="Search SEC EDGAR (data.sec.gov) for company CIK and recent 10-K, 10-Q, and 8-K filings.",
        input_schema=SecSearchInput,
        handler=sec_edgar_search,
        category="filings",
        authority_rank=1,
        tags=["sec", "filings", "primary"],
    )
    reg.register(
        name="sec_filing_extractor",
        description="Extract audited XBRL financial metrics (Revenue, Net Income, EPS, Debt, Cash) and Item 1A/7 excerpts from SEC 10-K.",
        input_schema=SecExtractorInput,
        handler=sec_filing_extractor,
        category="filings",
        authority_rank=1,
        timeout_seconds=35.0,
        tags=["sec", "xbrl", "risks", "mda"],
    )
    reg.register(
        name="market_quote_tool",
        description="Retrieve live market price, market cap, 52-week range, beta, sector, and analyst targets via yfinance.",
        input_schema=TickerInput,
        handler=market_quote_tool,
        category="market",
        authority_rank=3,
        tags=["quote", "price", "market"],
    )
    reg.register(
        name="financial_statements_tool",
        description="Retrieve multi-year income statement, balance sheet, and cash flow statements via yfinance.",
        input_schema=TickerInput,
        handler=financial_statements_tool,
        category="fundamentals",
        authority_rank=3,
        tags=["financials", "statements"],
    )
    reg.register(
        name="valuation_ratios_tool",
        description="Compute P/E, Forward P/E, EV/EBITDA, P/B, ROE, margins, debt-to-equity, and FCF yield.",
        input_schema=TickerInput,
        handler=valuation_ratios_tool,
        category="fundamentals",
        authority_rank=3,
        tags=["valuation", "ratios"],
    )
    reg.register(
        name="earnings_transcript_tool",
        description="Parse uploaded earnings call transcript or fetch public earnings commentary and management guidance.",
        input_schema=TranscriptInput,
        handler=earnings_transcript_tool,
        category="qualitative",
        authority_rank=2,
        tags=["earnings", "guidance", "sentiment"],
    )
    reg.register(
        name="financial_news_tool",
        description="Fetch recent UTC-timestamped company news and sentiment via Finnhub, NewsAPI, or Google News RSS.",
        input_schema=NewsInput,
        handler=financial_news_tool,
        category="news",
        authority_rank=4,
        tags=["news", "catalysts", "sentiment"],
    )
    reg.register(
        name="web_search_tool",
        description="Live web search for macro context, competitors, and recent catalysts via Tavily or DuckDuckGo.",
        input_schema=WebSearchInput,
        handler=web_search_tool,
        category="search",
        authority_rank=4,
        tags=["web", "search", "catalysts"],
    )
    reg.register(
        name="peer_comparison_tool",
        description="Compare target ticker valuation, margins, ROE, and growth against 2-3 industry peers.",
        input_schema=PeerInput,
        handler=peer_comparison_tool,
        category="benchmarking",
        authority_rank=3,
        tags=["peers", "matrix", "comparison"],
    )
    reg.register(
        name="technical_summary_tool",
        description="Calculate SMA 50/200, RSI-14, annualized volatility, max drawdown, and price history.",
        input_schema=TechnicalInput,
        handler=technical_summary_tool,
        category="technical",
        authority_rank=3,
        tags=["technicals", "momentum", "charts"],
    )
    reg.register(
        name="macro_context_tool",
        description="Compare stock returns against S&P 500, NASDAQ, VIX, 10Y Treasury yield, and matched sector ETF.",
        input_schema=MacroInput,
        handler=macro_context_tool,
        category="macro",
        authority_rank=3,
        tags=["macro", "etf", "benchmark"],
    )
    return reg
