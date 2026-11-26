import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { firstValueFrom } from 'rxjs';
import { StockService } from '../services/stock.service';
import { ClaudeStockData } from '../models/stock';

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

  /** Fetched Claude stock rows (web search via AI provider). */
  readonly rows = signal<ClaudeStockData[]>([]);

  /** Whether data is being (re)fetched. */
  readonly loading = signal(false);

  /** Error message if fetching fails entirely. */
  readonly error = signal('');

  ngOnInit() {
    this.loadConfig();
    setInterval(() => this.loadClaudeData(), 30_000);
  }

  /** Fetch the configured symbol list from the backend. */
  loadConfig() {
    this.stockService.getConfig().subscribe({
      next: (cfg) => {
        this.symbolList.set(cfg.symbols || []);
        this.loadClaudeData();
      },
      error: () => {
        // Fall back to a sensible default if config is unavailable.
        this.symbolList.set(['NVDA']);
        this.loadClaudeData();
      },
    });
  }

  /** Fetch Claude stock data for each configured symbol in parallel. */
  loadClaudeData() {
    const symbols = this.symbolList();
    if (symbols.length === 0) {
      this.loading.set(false);
      return;
    }
    this.loading.set(true);
    this.error.set('');
    const requests = symbols.map((s) => firstValueFrom(this.stockService.getClaudeStock(s)));
    Promise.allSettled(requests).then((results) => {
      const rows = results
        .filter((r): r is PromiseFulfilledResult<ClaudeStockData> => r.status === 'fulfilled')
        .map((r) => r.value);
      this.rows.set(rows);
      this.loading.set(false);
      if (rows.length === 0) {
        this.error.set('Failed to load stock data from Claude.');
      }
    });
  }
}