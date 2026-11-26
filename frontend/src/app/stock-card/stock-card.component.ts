import { AfterViewInit, Component, input, output, ViewChild } from '@angular/core';
import { ElementRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { StockQuote } from '../models/stock';

@Component({
  selector: 'app-stock-card',
  imports: [CommonModule],
  templateUrl: 'stock-card.component.html',
  styleUrl: 'stock-card.component.css',
  host: {
    class: 'stock-card',
  },
})
export class StockCardComponent implements AfterViewInit {
  /** Incoming symbol from parent. */
  readonly symbol = input.required<string>({ alias: 'symbol' });

  /** Current quote data. */
  readonly quote = input<StockQuote | undefined>();

  /** Emitted when user clicks remove. */
  readonly remove = output<void>();

  /** Emitted when user double-clicks to edit details. */
  readonly detailsRequested = output<string>();

  @ViewChild('sparklineCanvas') private canvas!: ElementRef<HTMLCanvasElement>;

  ngAfterViewInit() {
    this.drawSparkline();
  }

  private drawSparkline() {
    const sym = this.symbol();
    // Deterministic but varied "price history" based on symbol hash
    const seed = sym.split('').reduce((h, c) => h * 31 + c.charCodeAt(0), 0);
    const ctx = this.canvas.nativeElement.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, this.canvas.nativeElement.width, this.canvas.nativeElement.height);
    ctx.strokeStyle = '#3b82f6';
    ctx.lineWidth = 2;
    ctx.beginPath();

    const w = this.canvas.nativeElement.clientWidth;
    const h = this.canvas.nativeElement.clientHeight;
    const padding = 4;
    const innerW = w - padding * 2;
    const innerH = h - padding * 2;

    ctx.moveTo(padding, innerH + padding);
    for (let i = 0; i < 20; i++) {
      const t = i / 19;
      const price = 50 + (seed % 100) / 10 + t * ((seed % 200) / 10 - 10);
      const x = padding + t * innerW;
      const y = padding + innerH - ((price - 50) / 5) * (innerH / 20);
      if (i > 0) ctx.lineTo(x, y);
    }
    ctx.stroke();
  }
}