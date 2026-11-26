import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import {
  StockQuote,
  WatchlistItem,
  MarketRow,
  ClaudeStockData,
} from '../models/stock';

const API_BASE = '/api';

@Injectable({ providedIn: 'root' })
export class StockService {
  constructor(private http: HttpClient) {}

  /** Full watchlist, each item resolved to a live quote. */
  getWatchlist(): Observable<WatchlistItem[]> {
    return this.http.get<WatchlistItem[]>(`${API_BASE}/watchlist`);
  }

  /** Add a symbol to the watchlist. */
  addSymbol(symbol: string): Observable<WatchlistItem> {
    return this.http.post<WatchlistItem>(`${API_BASE}/watchlist`, { symbol });
  }

  /** Remove a symbol from the watchlist. */
  removeSymbol(symbol: string): Observable<{ status: string; symbol: string }> {
    return this.http.delete<{ status: string; symbol: string }>(
      `${API_BASE}/watchlist/${encodeURIComponent(symbol)}`
    );
  }

  /** Single quote lookup. */
  getQuote(symbol: string): Observable<StockQuote> {
    return this.http.get<StockQuote>(`${API_BASE}/stocks/${encodeURIComponent(symbol)}`);
  }

  /** Market summary: today's close vs current price for given symbols. */
  getMarketSummary(symbols: string): Observable<MarketRow[]> {
    return this.http.get<MarketRow[]>(`${API_BASE}/market/summary`, { params: { symbols } });
  }

  /** Configured ticker symbols (from backend config.json). */
  getConfig(): Observable<{ symbols: string[] }> {
    return this.http.get<{ symbols: string[] }>(`${API_BASE}/config`);
  }

  /** Stock data from Claude (per claude-prompts/stock-price.md lookup). */
  getClaudeStock(symbol: string): Observable<ClaudeStockData> {
    return this.http.get<ClaudeStockData>(
      `${API_BASE}/claude/stock/${encodeURIComponent(symbol)}`
    );
  }

  health(): Observable<{ status: string; service: string }> {
    return this.http.get<{ status: string; service: string }>(`${API_BASE}/health`);
  }
}