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