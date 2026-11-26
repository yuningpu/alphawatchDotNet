"""Alpha Watch - FastAPI backend.

A stock watchlist tracker:
  - Maintains a watchlist of ticker symbols (in-memory, JSON-file backed)
  - Fetches live quotes via yfinance (Yahoo Finance) with a graceful
    fallback to realistic mock data when offline or the API is flaky.

Run:
    uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
log = logging.getLogger("alpha-watch")

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
DATA_FILE = BACKEND_DIR / "watchlist.json"

# ---------------------------------------------------------------------------
# Mock quote generator - used only when yfinance is unavailable (offline,
# rate-limited, etc). Keeps the UI usable end-to-end without network access.
# ---------------------------------------------------------------------------

_MOCK_BASE = {
    "AAPL": 187.50, "MSFT": 378.90, "GOOGL": 141.20, "AMZN": 178.35,
    "NVDA": 875.40, "TSLA": 248.75, "META": 505.60, "JPM": 198.20,
    "V": 276.40, "JNJ": 156.80, "WMT": 67.25, "XOM": 118.90,
    "PLTR": 78.50, "AMD": 162.30,
}


def _mock_quote(symbol: str) -> dict[str, Any]:
    base = _MOCK_BASE.get(symbol.upper(), 100.0)
    # Deterministic wobble so repeated calls look like a market, not noise.
    seed = sum(ord(c) for c in symbol) + int(time.time() // 60)
    price = base * (1 + ((seed % 70) - 35) / 1000.0)
    return {
        "symbol": symbol.upper(),
        "price": round(price, 2),
        "change": round(price - base, 2),
        "changePercent": round((price - base) / base * 100, 2),
        "currency": "USD",
        "exchange": "MOCK",
        "name": f"Mock {symbol.upper()} Corp",
        "mock": True,
        "timestamp": int(time.time()),
    }


def _live_quote(symbol: str) -> dict[str, Any] | None:
    """Fetch a live quote via yfinance. Returns None when unavailable."""
    try:
        import yfinance as yf  # local import so install is optional
        ticker = yf.Ticker(symbol)
        info = ticker.fast_info
        price = float(info.get("last_price") or info.get("lastPrice") or 0.0)
        if not price:
            return None
        prev = float(info.get("previous_close") or price)
        change = price - prev
        return {
            "symbol": symbol.upper(),
            "price": round(price, 2),
            "change": round(change, 2),
            "changePercent": round(change / prev * 100, 2) if prev else 0.0,
            "currency": str(info.get("currency", "USD")),
            "exchange": str(info.get("exchange", "N/A")),
            "name": str(ticker.info.get("shortName", symbol.upper())),
            "mock": False,
            "timestamp": int(time.time()),
        }
    except Exception as exc:  # noqa: BLE001 - we fall back to mock
        log.warning("yfinance failed for %s: %s", symbol, exc)
        return None


def get_quote(symbol: str) -> dict[str, Any]:
    quote = _live_quote(symbol)
    if quote is None:
        quote = _mock_quote(symbol)
    return quote


# ---------------------------------------------------------------------------
# Market summary: today's close vs current (after-hours) price
# ---------------------------------------------------------------------------

def _mock_summary(symbol: str) -> dict[str, Any]:
    base = _MOCK_BASE.get(symbol.upper(), 100.0)
    # Deterministic after-hours drift so repeats look stable per symbol.
    seed = sum(ord(c) for c in symbol.upper())
    drift = ((seed % 61) - 30) / 500.0  # about -6% .. +6%
    current = base * (1 + drift)
    change = current - base
    return {
        "symbol": symbol.upper(),
        "close": round(base, 2),
        "current": round(current, 2),
        "change": round(change, 2),
        "changePercent": round(change / base * 100, 2) if base else 0.0,
        "mock": True,
    }


def _live_summary(symbol: str) -> dict[str, Any] | None:
    """Fetch today's close + current price via yfinance. Returns None when unavailable."""
    try:
        import yfinance as yf  # local import so install is optional
        ticker = yf.Ticker(symbol)
        fi = ticker.fast_info
        current = float(fi.get("last_price") or fi.get("lastPrice") or 0.0)
        if not current:
            return None
        # Today's regular-session close from today's history.
        try:
            hist = ticker.history(period="1d")
            close = float(hist["Close"].iloc[-1]) if not hist.empty else float(fi.get("previous_close") or current)
        except Exception:
            close = float(fi.get("previous_close") or current)
        change = current - close
        return {
            "symbol": symbol.upper(),
            "close": round(close, 2),
            "current": round(current, 2),
            "change": round(change, 2),
            "changePercent": round(change / close * 100, 2) if close else 0.0,
            "mock": False,
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("yfinance summary failed for %s: %s", symbol, exc)
        return None


def get_summary(symbol: str) -> dict[str, Any]:
    row = _live_summary(symbol)
    if row is None:
        row = _mock_summary(symbol)
    return row


# ---------------------------------------------------------------------------
# Watchlist persistence (JSON file, survives restarts)
# ---------------------------------------------------------------------------

def _load_watchlist() -> list[str]:
    if DATA_FILE.exists():
        try:
            data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(s).upper() for s in data]
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not read watchlist file: %s", exc)
    return ["AAPL", "MSFT", "NVDA"]


def _save_watchlist(symbols: list[str]) -> None:
    try:
        DATA_FILE.write_text(json.dumps(symbols, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not persist watchlist: %s", exc)


watchlist: list[str] = _load_watchlist()


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class QuoteResponse(BaseModel):
    symbol: str
    price: float
    change: float
    changePercent: float
    currency: str
    exchange: str
    name: str
    mock: bool
    timestamp: int


class MarketRow(BaseModel):
    symbol: str
    close: float
    current: float
    change: float
    changePercent: float
    mock: bool


class WatchlistItem(BaseModel):
    symbol: str
    quote: QuoteResponse


class AddRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=10, pattern=r"^[A-Za-z.]+$")

    @field_validator("symbol")
    @classmethod
    def normalize(cls, v: str) -> str:
        return v.strip().upper()


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Alpha Watch API",
    description="Stock watchlist tracker backend",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200", "http://127.0.0.1:4200"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "alpha-watch"}


@app.get("/api/watchlist", response_model=list[WatchlistItem])
def list_watchlist() -> list[WatchlistItem]:
    items: list[WatchlistItem] = []
    for symbol in watchlist:
        items.append(WatchlistItem(symbol=symbol, quote=get_quote(symbol)))
    return items


@app.post("/api/watchlist", response_model=WatchlistItem)
def add_to_watchlist(req: AddRequest) -> WatchlistItem:
    symbol = req.symbol.upper()
    if symbol in watchlist:
        raise HTTPException(status_code=409, detail=f"{symbol} is already on the watchlist")
    watchlist.append(symbol)
    _save_watchlist(watchlist)
    return WatchlistItem(symbol=symbol, quote=get_quote(symbol))


@app.delete("/api/watchlist/{symbol}", response_model=dict[str, str])
def remove_from_watchlist(symbol: str) -> dict[str, str]:
    symbol = symbol.upper()
    if symbol not in watchlist:
        raise HTTPException(status_code=404, detail=f"{symbol} not on watchlist")
    watchlist.remove(symbol)
    _save_watchlist(watchlist)
    return {"status": "removed", "symbol": symbol}


@app.get("/api/market/summary", response_model=list[MarketRow])
def market_summary(symbols: str = "NVDA,PLTR,AMD") -> list[MarketRow]:
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip()][:20]
    return [MarketRow(**get_summary(s)) for s in syms]


@app.get("/api/stocks/{symbol}", response_model=QuoteResponse)
def get_stock(symbol: str) -> QuoteResponse:
    return QuoteResponse(**get_quote(symbol.upper()))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
