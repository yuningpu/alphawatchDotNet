export interface StockQuote {
  symbol: string;
  price: number;
  change: number;
  changePercent: number;
  currency: string;
  exchange: string;
  name: string;
  mock: boolean;
  timestamp: number;
}

export interface WatchlistItem {
  symbol: string;
  quote: StockQuote;
}

export interface MarketRow {
  symbol: string;
  close: number;       // today's close (current price)
  current_price: number; // current / after-hours price
  change: number;
  changePercent: number;
  mock: boolean;
}

/** Claude stock lookup response (from claude-prompts/stock-price.md). */
export interface ClaudeStockData {
  ticker: string;
  company_name: string | null;
  exchange: string | null;
  currency: string | null;
  market_session: string | null;
  as_of: string | null;
  current_price: number | null;
  current_change: number | null;
  current_change_pct: number | null;
  regular_session: {
    date: string | null;
    open: number | null;
    high: number | null;
    low: number | null;
    close: number | null;
    previous_close: number | null;
    change: number | null;
    change_pct: number | null;
    volume: number | null;
  } | null;
  extended_hours: {
    session: string | null;
    price: number | null;
    change_from_close: number | null;
    change_from_close_pct: number | null;
    high: number | null;
    low: number | null;
  } | null;
  fundamentals: {
    market_cap: number | null;
    pe_ratio_ttm: number | null;
    eps_ttm: number | null;
    dividend_yield_pct: number | null;
    week_52_high: number | null;
    week_52_low: number | null;
    avg_volume: number | null;
    beta: number | null;
  } | null;
  next_earnings_date: string | null;
  sources: string[];
}