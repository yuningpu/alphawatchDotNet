Look up the latest stock data for {TICKER} using web search (use multiple sources and pick the most recent quote). Return ONLY a JSON object, no prose, no markdown fences, matching this schema exactly. Use null for any field you cannot verify. All prices in USD, numbers not strings. Timestamps in ISO 8601 with America/New_York offset.

{
  "ticker": "string",
  "company_name": "string",
  "exchange": "string",
  "currency": "USD",
  "market_session": "pre_market | regular | after_hours | closed",
  "as_of": "ISO 8601 timestamp of the current_price quote",
  "current_price": number,
  "current_change": number,
  "current_change_pct": number,
  "regular_session": {
    "date": "YYYY-MM-DD",
    "open": number,
    "high": number,
    "low": number,
    "close": number,
    "previous_close": number,
    "change": number,
    "change_pct": number,
    "volume": number
  },
  "extended_hours": {
    "session": "pre_market | after_hours | null",
    "price": number,
    "change_from_close": number,
    "change_from_close_pct": number,
    "high": number,
    "low": number
  },
  "fundamentals": {
    "market_cap": number,
    "pe_ratio_ttm": number,
    "eps_ttm": number,
    "dividend_yield_pct": number,
    "week_52_high": number,
    "week_52_low": number,
    "avg_volume": number,
    "beta": number
  },
  "next_earnings_date": "YYYY-MM-DD or null",
  "sources": ["url", "..."]
}

Rules:
- current_change and current_change_pct are relative to previous_close (total move since yesterday's close).
- change_from_close fields are relative to today's regular-session close.
- Percentages as plain numbers (e.g. -3.91, not "-3.91%" or -0.0391).
- If the market is closed (weekend/holiday), regular_session reflects the most recent trading day and market_session is "closed".