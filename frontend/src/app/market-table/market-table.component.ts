import { Component, inject, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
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

  /** Symbols shown in the summary table. */
  readonly symbols = 'NVDA,PLTR,AMD';

  /** Parsed symbol list for rendering placeholder rows while loading. */
  readonly symbolList = this.symbols.split(',').map((s) => s.trim());

  /** Fetched rows. */
  readonly rows = signal<MarketRow[]>([]);

  /** Whether the initial fetch is in flight. */
  readonly loading = signal(false);

  /** Error message if the fetch fails entirely. */
  readonly error = signal('');

  ngOnInit() {
    this.load();
    setInterval(() => this.load(), 30_000);
  }

  load() {
    this.loading.set(true);
    this.error.set('');
    this.stockService.getMarketSummary(this.symbols).subscribe({
      next: (rows) => {
        this.rows.set(rows);
        this.loading.set(false);
      },
      error: () => {
        this.error.set('Failed to load market summary.');
        this.loading.set(false);
      },
    });
  }
}