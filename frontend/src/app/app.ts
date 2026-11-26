import { Component, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { RouterOutlet } from '@angular/router';
import { WatchlistComponent } from './watchlist/watchlist.component';
import { MarketTableComponent } from './market-table/market-table.component';

@Component({
  selector: 'app-root',
  imports: [CommonModule, RouterOutlet, WatchlistComponent, MarketTableComponent],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  protected readonly title = signal('Alpha Watch');
}