"""Unit tests for Module 2 (11 registered tools & timestamp hygiene helpers)."""

from __future__ import annotations

from tools.common import format_large_number, normalize_timestamp_utc
from tools.register import build_default_registry


def test_minimum_ten_plus_tools_registered():
    reg = build_default_registry()
    names = set(reg.names())
    expected = {
        "sec_edgar_search",
        "sec_filing_extractor",
        "market_quote_tool",
        "financial_statements_tool",
        "valuation_ratios_tool",
        "earnings_transcript_tool",
        "financial_news_tool",
        "web_search_tool",
        "peer_comparison_tool",
        "technical_summary_tool",
        "macro_context_tool",
    }
    assert len(names) >= 11
    assert expected.issubset(names)


def test_timestamp_normalization_and_formatting():
    assert normalize_timestamp_utc("2025-10-31").endswith("Z")
    assert normalize_timestamp_utc("2025-10-31").startswith("2025-10-31T00:00:00")
    assert normalize_timestamp_utc(1730000000).endswith("Z")
    assert normalize_timestamp_utc("Wed, 01 Oct 2025 14:30:00 GMT").endswith("Z")
    assert format_large_number(3_400_000_000_000) == "$3.40T"
    assert format_large_number(95_200_000_000) == "$95.20B"
    assert format_large_number(12_500_000) == "$12.50M"
