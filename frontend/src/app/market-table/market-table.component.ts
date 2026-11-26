import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { firstValueFrom } from 'rxjs';
import { StockService } from '../services/stock.service';
import { MarketRow } from '../models/stock';

@Component({
  selector: 'app-market-table',
  imports: [CommonModule],
  templateUrl: './market-table.component.html',
  styleUrl: './market-table.component.css',
})
export class MarketTableComponent implements OnInit {
  private stockService = inject(StockService);

  /** Symbols configured in backend/config.json (fetched at runtime). */
  readonly symbolList = signal<string[]>([]);

  /** Fetched market rows from Finnhub (real data). */
  readonly rows = signal<MarketRow[]>([]);

  /** Whether data is being (re)fetched. */
  readonly loading = signal(false);

  /** Error message if fetching fails entirely. */
  readonly error = signal('');

  ngOnInit() {
    this.loadConfig();
    setInterval(() => this.loadSummary(), 30_000);
  }

  /** Fetch the configured symbol list from the backend. */
  loadConfig() {
    this.stockService.getConfig().subscribe({
      next: (cfg) => {
        this.symbolList.set(cfg.symbols || []);
        this.loadSummary();
      },
      error: () => {
        // Fall back to a sensible default if config is unavailable.
        this.symbolList.set(['NVDA']);
        this.loadSummary();
      },
    });
  }

  /** Fetch real market data from Finnhub for all configured symbols. */
  loadSummary() {
    const symbols = this.symbolList();
    if (symbols.length === 0) {
      this.loading.set(false);
      return;
    }
    this.loading.set(true);
    this.error.set('');
    // getMarketSummary accepts a comma-separated list of symbols
    firstValueFrom(this.stockService.getMarketSummary(symbols.join(',')))
      .then((rows) => {
        this.rows.set(rows);
        this.loading.set(false);
        if (rows.length === 0) {
          this.error.set('No market data available from Finnhub.');
        }
      })
      .catch(() => {
        this.error.set('Failed to load market data from Finnhub.');
        this.loading.set(false);
      });
  }
}