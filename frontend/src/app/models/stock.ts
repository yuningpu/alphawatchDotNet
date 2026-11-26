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
  close: number;
  current: number;
  change: number;
  changePercent: number;
  mock: boolean;
}