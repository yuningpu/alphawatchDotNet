import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { StockService } from '../services/stock.service';
import { WatchlistItem } from '../models/stock';
import { StockCardComponent } from '../stock-card/stock-card.component';
import { FormsModule } from '@angular/forms';

@Component({
  selector: 'app-watchlist',
  imports: [CommonModule, StockCardComponent, FormsModule],
  templateUrl: 'watchlist.component.html',
  styleUrl: 'watchlist.component.css',
})
export class WatchlistComponent {
  private stockService = inject(StockService);

  /** Symbols currently being watched. */
  readonly symbols = signal<string[]>([]);

  /** Resolved watchlist items (symbol + quote). */
  readonly items = signal<WatchlistItem[]>([]);

  /** Input text for adding a new ticker. */
  newSymbol = '';

  /** Last error message shown to user. */
  error = '';

  /** Whether a quote fetch is in flight. */
  loading = false;

  /** Initial load + periodic refresh every 30 seconds. */
  constructor() {
    this.load();
    setInterval(() => this.load(), 30_000);
  }

  /** Fetch watchlist from backend and resolve quotes. */
  load() {
    this.loading = true;
    this.error = '';
    this.stockService.getWatchlist().subscribe({
      next: (list) => {
        this.items.set(list);
        this.symbols.set(list.map((i) => i.symbol));
        this.loading = false;
      },
      error: () => {
        this.error = 'Failed to load watchlist. Is the backend running on port 8000?';
        this.loading = false;
      },
    });
  }

  /** Add a new ticker to the watchlist. */
  addSymbol(event: Event) {
    event.preventDefault();
    const value = this.newSymbol.trim().toUpperCase();
    this.newSymbol = '';
    if (!value) return;
    if (this.symbols().includes(value)) {
      this.error = `${value} is already on your watchlist.`;
      return;
    }
    this.loading = true;
    this.stockService.addSymbol(value).subscribe({
      next: () => this.load(),
      error: () => {
        this.error = `Could not add ${value}.`;
        this.loading = false;
      },
    });
  }

  /** Remove a symbol from the watchlist. */
  removeSymbol(symbol: string) {
    this.loading = true;
    this.stockService.removeSymbol(symbol).subscribe({
      next: () => this.load(),
      error: () => {
        this.error = `Could not remove ${symbol}.`;
        this.loading = false;
      },
    });
  }

  isMock(item: WatchlistItem): boolean {
    return !!item.quote?.mock;
  }
}