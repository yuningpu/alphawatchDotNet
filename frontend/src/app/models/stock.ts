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
  close: number;          // today's close (current price)
  previous_close: number; // previous close (yesterday)
  change: number;
  changePercent: number;
  mock: boolean;
}