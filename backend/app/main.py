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

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
log = logging.getLogger("alpha-watch")

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
DATA_FILE = BACKEND_DIR / "watchlist.json"

# Load environment variables from backend/.env (never committed to git)
load_dotenv(BACKEND_DIR / ".env")
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "").strip()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()

# Placeholder prompt - customize this to change how Claude analyzes a stock.
# The {symbol} and {quote_block} placeholders are filled in per request.
CLAUDE_PROMPT_TEMPLATE = """You are a market analyst for a stock watchlist app.

Here is the latest data for {symbol}:
{quote_block}

Using ONLY the data above, write a concise plain-English summary (2-3 sentences)
describing the current price and the day's move. Do not invent prices and do not
give financial advice."""

# Claude client (only created when an API key is present)
_claude_client = None
if ANTHROPIC_API_KEY:
    try:
        from anthropic import Anthropic

        _claude_client = Anthropic(api_key=ANTHROPIC_API_KEY)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not initialize Anthropic client: %s", exc)
        _claude_client = None

# Configured symbols (never hardcoded - see app/config.json)
CONFIG_FILE = APP_DIR / "config.json"
try:
    _cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    CONFIG_SYMBOLS = [str(s).strip().upper() for s in _cfg.get("symbols", []) if str(s).strip()]
except Exception:
    CONFIG_SYMBOLS = ["NVDA"]

# ---------------------------------------------------------------------------
# Finnhub live quotes (preferred when FINNHUB_API_KEY is set)
# ---------------------------------------------------------------------------

def _finnhub_quote(symbol: str) -> dict[str, Any] | None:
    """Fetch a quote from Finnhub. Returns None when key missing or request fails."""
    if not FINNHUB_API_KEY:
        return None
    try:
        resp = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": symbol.upper(), "token": FINNHUB_API_KEY},
            timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        current = float(data.get("c") or 0.0)
        if not current:
            return None
        return {
            "symbol": symbol.upper(),
            "price": round(current, 2),
            "change": round(float(data.get("d") or 0.0), 2),
            "changePercent": round(float(data.get("dp") or 0.0), 2),
            "currency": "USD",
            "exchange": "FINNHUB",
            "name": symbol.upper(),
            "mock": False,
            "timestamp": int(data.get("t") or time.time()),
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("Finnhub quote failed for %s: %s", symbol, exc)
        return None


def _finnhub_summary(symbol: str) -> dict[str, Any] | None:
    """Finnhub summary: today's close vs current price.

    Finnhub's free /quote endpoint returns ``c`` (current price) and
    ``pc`` (previous close). After the regular session ends, ``c`` holds
    today's closing price / latest price, so ``close`` below is today's
    close. There is no separate after-hours field on the free tier, so
    the current price doubles as the after-hours current price.
    Returns None on failure.
    """
    if not FINNHUB_API_KEY:
        return None
    try:
        resp = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": symbol.upper(), "token": FINNHUB_API_KEY},
            timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        current = float(data.get("c") or 0.0)      # today's close / current price
        prev_close = float(data.get("pc") or 0.0)  # previous close (yesterday)
        if not current or not prev_close:
            return None
        change = current - prev_close
        return {
            "symbol": symbol.upper(),
            "close": round(current, 2),       # today's close (current price)
            "current_price": round(current, 2),   # current / after-hours price
            "change": round(change, 2),
            "changePercent": round(change / prev_close * 100, 2),
            "mock": False,
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("Finnhub summary failed for %s: %s", symbol, exc)
        return None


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
    quote = _finnhub_quote(symbol)
    if quote is None:
        quote = _live_quote(symbol)
    if quote is None:
        raise HTTPException(
            status_code=503, detail=f"Could not fetch quote for {symbol}"
        )
    return quote


# ---------------------------------------------------------------------------
# Market summary: today's close vs current (after-hours) price
# ---------------------------------------------------------------------------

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
        prev_close = float(fi.get("previous_close") or close)
        change = current - close
        return {
            "symbol": symbol.upper(),
            "close": round(close, 2),       # today's close
            "previous_close": round(prev_close, 2),
            "change": round(change, 2),
            "changePercent": round(change / prev_close * 100, 2) if prev_close else 0.0,
            "mock": False,
        }
    except Exception as exc:  # noqa: BLE001
        log.warning("yfinance summary failed for %s: %s", symbol, exc)
        return None


def get_summary(symbol: str) -> dict[str, Any]:
    row = _finnhub_summary(symbol)
    if row is None:
        row = _live_summary(symbol)
    if row is None:
        raise HTTPException(
            status_code=503, detail=f"Could not fetch summary for {symbol}"
        )
    return row


# ---------------------------------------------------------------------------
# Claude analysis (AI-powered stock commentary)
# ---------------------------------------------------------------------------


class ClaudeAnalysisRequest(BaseModel):
    symbol: str


class ClaudeAnalysisResponse(BaseModel):
    symbol: str
    quote: dict[str, Any]
    analysis: str
    mock: bool


def _build_quote_block(quote: dict[str, Any]) -> str:
    """Turn a quote dict into a short text block for Claude."""
    lines = []
    if "price" in quote:
        lines.append(f"Current price: ${quote['price']}")
    if "close" in quote:
        lines.append(f"Close (today): ${quote['close']}")
    if "current_price" in quote:
        lines.append(f"Current price: ${quote['current_price']}")
    if "change" in quote:
        lines.append(f"Change: {quote['change']} ({quote.get('changePercent', 0)}%)")
    if "currency" in quote:
        lines.append(f"Currency: {quote['currency']}")
    if "exchange" in quote:
        lines.append(f"Exchange: {quote['exchange']}")
    if "name" in quote:
        lines.append(f"Name: {quote['name']}")
    return "\n".join(lines)


def _claude_analysis(symbol: str, quote: dict[str, Any]) -> str | None:
    """Ask Claude to summarize the stock quote using CLAUDE_PROMPT_TEMPLATE.

    Returns None when Claude is not configured or the call fails.
    """
    if _claude_client is None:
        return None
    try:
        quote_block = _build_quote_block(quote)
        prompt = CLAUDE_PROMPT_TEMPLATE.replace("{symbol}", symbol.upper()).replace(
            "{quote_block}", quote_block
        )
        response = _claude_client.messages.create(
            model="claude-3-5-sonnet-20241022",
            max_tokens=300,
            temperature=0.7,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(
            block.text for block in response.content if hasattr(block, "text")
        ).strip()
        return text or None
    except Exception as exc:  # noqa: BLE001
        log.warning("Claude analysis failed for %s: %s", symbol, exc)
        return None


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
    close: float       # today's close (current price)
    current_price: float  # current / after-hours price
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
        try:
            items.append(WatchlistItem(symbol=symbol, quote=get_quote(symbol)))
        except HTTPException:
            log.warning("Skipping watchlist symbol %s - quote unavailable", symbol)
            continue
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


@app.get("/api/config", response_model=dict[str, list[str]])
def get_config() -> dict[str, list[str]]:
    return {"symbols": CONFIG_SYMBOLS}


@app.get("/api/market/summary", response_model=list[MarketRow])
def market_summary(symbols: str = "") -> list[MarketRow]:
    if symbols:
        syms = [s.strip().upper() for s in symbols.split(",") if s.strip()][:20]
    else:
        syms = list(CONFIG_SYMBOLS)[:20]
    results: list[MarketRow] = []
    for s in syms:
        try:
            results.append(MarketRow(**get_summary(s)))
        except HTTPException:
            log.warning("Skipping symbol %s - market data unavailable", s)
            continue
    return results


@app.get("/api/claude/analysis/{symbol}", response_model=ClaudeAnalysisResponse)
def claude_analysis(symbol: str) -> ClaudeAnalysisResponse:
    """Get Claude's AI analysis of a stock quote.

    Requires ANTHROPIC_API_KEY in backend/.env.
    The prompt is defined by CLAUDE_PROMPT_TEMPLATE at the top of this file.
    """
    quote = get_quote(symbol.upper())
    analysis = _claude_analysis(symbol.upper(), quote)
    if analysis is None:
        raise HTTPException(
            status_code=503,
            detail="Claude analysis unavailable. Check ANTHROPIC_API_KEY and prompt template.",
        )
    return ClaudeAnalysisResponse(
        symbol=symbol.upper(),
        quote=quote,
        analysis=analysis,
        mock=quote.get("mock", False),
    )


@app.get("/api/stocks/{symbol}", response_model=QuoteResponse)
def get_stock(symbol: str) -> QuoteResponse:
    return QuoteResponse(**get_quote(symbol.upper()))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
