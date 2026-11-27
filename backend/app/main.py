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
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
import requests
from botocore.exceptions import ClientError
from dotenv import dotenv_values, load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s")
log = logging.getLogger("alpha-watch")

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
DATA_FILE = BACKEND_DIR / "watchlist.json"

# Load environment variables from backend/.env (never committed to git)
_ENV_FILE = BACKEND_DIR / ".env"
load_dotenv(_ENV_FILE)
# Parse the .env directly too, so an empty pre-existing env var (e.g. set to ""
# in the shell/IDE) does not shadow the real value from the file.
_ENV_VALUES = dotenv_values(_ENV_FILE)


def _get_secret(name: str) -> str:
    """Return a config value, preferring a non-empty environment variable,
    then falling back to the value from backend/.env."""
    value = (os.getenv(name) or "").strip()
    if not value:
        value = (_ENV_VALUES.get(name) or "").strip()
    return value


FINNHUB_API_KEY = _get_secret("FINNHUB_API_KEY")
ANTHROPIC_API_KEY = _get_secret("ANTHROPIC_API_KEY")

# Claude client (only created when an API key is present)
_claude_client = None
if ANTHROPIC_API_KEY:
    try:
        from anthropic import Anthropic

        # Explicit base_url to avoid an ANTHROPIC_BASE_URL env var that may point
        # at OpenRouter; we want Anthropic's own API.
        _claude_client = Anthropic(
            api_key=ANTHROPIC_API_KEY,
            base_url="https://api.anthropic.com",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not initialize Anthropic client: %s", exc)
        _claude_client = None

# Gemini client (initialized whenever an API key is present)
GEMINI_API_KEY = _get_secret("GEMINI_API_KEY")
AI_PROVIDER = _get_secret("AI_PROVIDER") or "claude"

_gemini_model = None
if GEMINI_API_KEY:
    try:
        import google.generativeai as genai

        genai.configure(api_key=GEMINI_API_KEY)
        _gemini_model = genai.GenerativeModel("gemini-flash-latest")
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not initialize Gemini client: %s", exc)
        _gemini_model = None

# OpenAI / ChatGPT client (initialized whenever an API key is present)
CHATGPT_API_KEY = _get_secret("CHATGPT_API_KEY")

_openai_client = None
if CHATGPT_API_KEY:
    try:
        from openai import OpenAI

        _openai_client = OpenAI(api_key=CHATGPT_API_KEY)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not initialize OpenAI client: %s", exc)
        _openai_client = None

# ---------------------------------------------------------------------------
# DynamoDB cache for AI stock lookups (cache-aside pattern)
# ---------------------------------------------------------------------------

DYNAMODB_TABLE_NAME = os.getenv("DYNAMODB_TABLE_NAME", "alpha-watch-stock-cache")
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "3600"))
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
_AWS_ACCESS_KEY_ID = _get_secret("AWS_ACCESS_KEY_ID")
_AWS_SECRET_ACCESS_KEY = _get_secret("AWS_SECRET_ACCESS_KEY")


class StockCache:
    """DynamoDB-backed cache for AI stock lookups.

    Stores the full AI provider response per symbol with a timestamp.
    On lookup, returns cached data only if it is newer than CACHE_TTL_SECONDS.
    """

    def __init__(self, namespace: str = ""):
        self.table_name = DYNAMODB_TABLE_NAME
        self.ttl_seconds = CACHE_TTL_SECONDS
        self.region = AWS_REGION
        self.namespace = namespace
        self._table = None

    def _key(self, symbol: str) -> str:
        # Different lookups (quote / summary / ai) store different shapes, so
        # they must not share a cache key.
        sym = symbol.upper()
        return f"{self.namespace}:{sym}" if self.namespace else sym

    @staticmethod
    def _to_dynamo(value: Any) -> Any:
        """DynamoDB rejects Python floats; round-trip through JSON as Decimal."""
        return json.loads(json.dumps(value), parse_float=Decimal)

    @staticmethod
    def _from_dynamo(value: Any) -> Any:
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
        if isinstance(value, dict):
            return {k: StockCache._from_dynamo(v) for k, v in value.items()}
        if isinstance(value, list):
            return [StockCache._from_dynamo(v) for v in value]
        return value

    @property
    def table(self):
        if self._table is None:
            kwargs: dict[str, Any] = {"region_name": self.region}
            # Pass credentials from .env explicitly so boto3 does not fall back
            # to a stale shared credentials file that can shadow them.
            if _AWS_ACCESS_KEY_ID and _AWS_SECRET_ACCESS_KEY:
                kwargs["aws_access_key_id"] = _AWS_ACCESS_KEY_ID
                kwargs["aws_secret_access_key"] = _AWS_SECRET_ACCESS_KEY
            self._table = boto3.resource("dynamodb", **kwargs).Table(self.table_name)
        return self._table

    def get(self, symbol: str) -> dict[str, Any] | None:
        # A cache problem must never break the price lookup, so catch broadly.
        try:
            resp = self.table.get_item(Key={"symbol": self._key(symbol)})
            item = resp.get("Item")
            if not item:
                return None
            cached_at = item.get("cached_at")
            if not cached_at:
                return None
            cached_time = datetime.fromisoformat(cached_at)
            if datetime.now(timezone.utc) - cached_time > timedelta(
                seconds=self.ttl_seconds
            ):
                return None
            return self._from_dynamo(item.get("data"))
        except Exception as exc:  # noqa: BLE001
            log.warning("Cache get failed for %s: %s", symbol, exc)
            return None

    def put(self, symbol: str, data: dict[str, Any]):
        try:
            self.table.put_item(
                Item={
                    "symbol": self._key(symbol),
                    "data": self._to_dynamo(data),
                    "cached_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Cache put failed for %s: %s", symbol, exc)


# ---------------------------------------------------------------------------
# Claude prompt files (editable .md files the user maintains)
# ---------------------------------------------------------------------------

PROMPTS_DIR = APP_DIR / "claude-prompts"
STOCK_PROMPT_FILE = PROMPTS_DIR / "stock-price.md"


def _load_prompt_template(file_path: Path) -> str | None:
    try:
        return file_path.read_text(encoding="utf-8").strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read prompt file %s: %s", file_path, exc)
        return None


STOCK_PROMPT_TEMPLATE = _load_prompt_template(STOCK_PROMPT_FILE)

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
    """Fetch a live quote via Yahoo Finance chart API with DynamoDB cache-aside.

    Uses the public chart endpoint (works even when yfinance's quoteSummary is
    rate-limited). Returns current price (postMarketPrice if available, else
    regularMarketPrice).

    Yahoo Finance is not an official API and rate-limits aggressively
    (IP-based 429). We make only one attempt per symbol — no retry loop — to
    avoid extending the block. Results are cached in DynamoDB for
    CACHE_TTL_SECONDS (default 1 hour).
    """
    cache = StockCache("quote")
    cached = cache.get(symbol)
    if cached is not None:
        log.info("Cache hit for %s (DynamoDB)", symbol)
        return cached

    try:
        import requests
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol.upper()}?range=1d&interval=1d"
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if resp.status_code != 200:
            raise ValueError(f"Yahoo chart returned HTTP {resp.status_code}")
        data = resp.json()
        result = data["chart"]["result"][0]
        meta = result["meta"]
        price = float(meta.get("postMarketPrice") or meta.get("regularMarketPrice") or 0.0)
        if not price:
            return None
        prev_close = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
        change = price - prev_close
        data_out = {
            "symbol": symbol.upper(),
            "price": round(price, 2),
            "change": round(change, 2),
            "changePercent": round(change / prev_close * 100, 2) if prev_close else 0.0,
            "currency": str(meta.get("currency") or "USD"),
            "exchange": str(meta.get("exchangeName") or "N/A"),
            "name": str(meta.get("shortName") or symbol.upper()),
            "mock": False,
            "timestamp": int(time.time()),
        }
        cache.put(symbol, data_out)
        return data_out
    except Exception as exc:  # noqa: BLE001
        log.warning("Yahoo Finance chart failed for %s: %s", symbol, exc)
        # Fall back to Finnhub (no after-hours, but reliable close price).
        try:
            quote = _finnhub_quote(symbol)
            if quote is not None:
                cache.put(symbol, quote)
            return quote
        except Exception as exc2:  # noqa: BLE001
            log.warning("Finnhub quote also failed for %s: %s", symbol, exc2)
            return None


def get_quote(symbol: str) -> dict[str, Any]:
    quote = _live_quote(symbol)
    if quote is None:
        quote = _finnhub_quote(symbol)
    if quote is None:
        raise HTTPException(
            status_code=503, detail=f"Could not fetch quote for {symbol}"
        )
    return quote


# ---------------------------------------------------------------------------
# Market summary: today's close vs current (after-hours) price
# ---------------------------------------------------------------------------

def _live_summary(symbol: str) -> dict[str, Any] | None:
    """Fetch today's close + current price via yfinance. Returns None when unavailable.

    Checks DynamoDB cache first; if a cached (non-expired) record exists,
    returns it without calling yfinance. Otherwise fetches from Yahoo Finance
    (preferred — it provides after-hours prices via postMarketPrice) and falls
    back to Finnhub if Yahoo Finance is rate-limited.

    Yahoo Finance is not an official API and rate-limits aggressively
    (IP-based 429). We make only one attempt per symbol — no retry loop — to
    avoid extending the block. Results are cached in DynamoDB for
    CACHE_TTL_SECONDS (default 1 hour).
    """
    cache = StockCache("summary")
    cached = cache.get(symbol)
    if cached is not None:
        log.info("Cache hit for %s (DynamoDB)", symbol)
        return cached

    # Yahoo Finance first — uses the chart API with 1-minute candles and
    # includePrePost=true so the latest candle close reflects the current /
    # after-hours price. regularMarketPrice is the regular-session close.
    try:
        import requests
        url = (
            f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol.upper()}"
            "?range=1d&interval=1m&includePrePost=true"
        )
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if resp.status_code != 200:
            raise ValueError(f"Yahoo chart returned HTTP {resp.status_code}")
        chart = resp.json()["chart"]["result"][0]
        meta = chart["meta"]

        # Today's regular-session close.
        close = float(meta.get("regularMarketPrice") or 0.0) or None
        if close is None:
            close = float(meta.get("chartPreviousClose") or 0.0)

        # Current price = last non-null 1-minute candle close (includes
        # after-hours/pre-market trades when includePrePost=true).
        current = None
        try:
            closes = chart["indicators"]["quote"][0]["close"]
            for c in reversed(closes):
                if c is not None:
                    current = float(c)
                    break
        except Exception:
            current = None
        if current is None:
            current = float(meta.get("postMarketPrice") or close or 0.0)

        prev_close = float(
            meta.get("chartPreviousClose") or meta.get("previousClose") or close or 0.0
        )

        if not close and not current:
            quote = _finnhub_summary(symbol)
            if quote is not None:
                cache.put(symbol, quote)
            return quote

        if not close:
            close = current
        if not current:
            current = close
        change = current - close
        data = {
            "symbol": symbol.upper(),
            "close": round(close, 2),
            "previous_close": round(prev_close, 2),
            "current_price": round(current, 2),
            "change": round(change, 2),
            # After-hours move is measured against today's close, like Yahoo.
            "changePercent": round(change / close * 100, 2) if close else 0.0,
            "mock": False,
        }
        cache.put(symbol, data)
        return data
    except Exception as exc:  # noqa: BLE001
        log.warning("Yahoo Finance summary failed for %s: %s", symbol, exc)
        # Last resort: Finnhub (no after-hours, but reliable close price).
        try:
            quote = _finnhub_summary(symbol)
            if quote is not None:
                cache.put(symbol, quote)
            return quote
        except Exception as exc2:  # noqa: BLE001
            log.warning("Finnhub summary also failed for %s: %s", symbol, exc2)
            return None


def get_summary(symbol: str) -> dict[str, Any]:
    row = _live_summary(symbol)
    if row is None:
        row = _finnhub_summary(symbol)
    if row is None:
        raise HTTPException(
            status_code=503, detail=f"Could not fetch summary for {symbol}"
        )
    return row


# ---------------------------------------------------------------------------
# Claude stock data lookup
# ---------------------------------------------------------------------------


def _claude_stock_data(symbol: str) -> dict[str, Any] | None:
    """Ask Claude to look up stock data using the prompt file and return parsed JSON.

    Returns None when Claude is not configured, the prompt is missing, or the call
    fails to return valid JSON.
    """
    if _claude_client is None:
        return None
    if STOCK_PROMPT_TEMPLATE is None:
        log.warning("Stock prompt template not loaded; cannot call Claude")
        return None
    try:
        prompt = STOCK_PROMPT_TEMPLATE.replace("{TICKER}", symbol.upper())
        response = _claude_client.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=8192,
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}],
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(
            block.text for block in response.content if hasattr(block, "text")
        ).strip()
        # Strip markdown fences if Claude added them despite the prompt rules
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
        data = json.loads(text)
        if not isinstance(data, dict) or "ticker" not in data:
            log.warning("Claude returned JSON without ticker field: %s", text[:200])
            return None
        return data
    except json.JSONDecodeError as exc:
        log.warning("Claude returned invalid JSON for %s: %s — text: %s", symbol, exc, text[:300])
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("Claude stock lookup failed for %s: %s", symbol, exc)
        return None


# ---------------------------------------------------------------------------
# Gemini stock data lookup
# ---------------------------------------------------------------------------


def _gemini_stock_data(symbol: str) -> dict[str, Any] | None:
    """Ask Gemini to look up stock data using the same prompt template format.

    Returns None when Gemini is not configured, or the call fails to return valid JSON.
    """
    if _gemini_model is None:
        return None
    if STOCK_PROMPT_TEMPLATE is None:
        log.warning("Stock prompt template not loaded; cannot call Gemini")
        return None
    try:
        prompt = STOCK_PROMPT_TEMPLATE.replace("{TICKER}", symbol.upper())
        response = _gemini_model.generate_content(prompt)
        text = response.text.strip()
        # Strip markdown fences if Gemini added them despite the prompt rules
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
        data = json.loads(text)
        if not isinstance(data, dict) or "ticker" not in data:
            log.warning("Gemini returned JSON without ticker field: %s", text[:200])
            return None
        return data
    except json.JSONDecodeError as exc:
        log.warning("Gemini returned invalid JSON for %s: %s — text: %s", symbol, exc, text[:300])
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("Gemini stock lookup failed for %s: %s", symbol, exc)
        return None


def _chatgpt_stock_data(symbol: str) -> dict[str, Any] | None:
    """Ask ChatGPT to look up stock data using the same prompt template.

    Returns None when ChatGPT is not configured, or the call fails to return valid JSON.
    """
    if _openai_client is None:
        return None
    if STOCK_PROMPT_TEMPLATE is None:
        log.warning("Stock prompt template not loaded; cannot call ChatGPT")
        return None
    try:
        prompt = STOCK_PROMPT_TEMPLATE.replace("{TICKER}", symbol.upper())
        response = _openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=1500,
            temperature=0.0,
        )
        text = response.choices[0].message.content.strip()
        # Strip markdown fences if ChatGPT added them despite the prompt rules
        if text.startswith("```json"):
            text = text[7:]
        if text.startswith("```"):
            text = text[3:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
        data = json.loads(text)
        if not isinstance(data, dict) or "ticker" not in data:
            log.warning("ChatGPT returned JSON without ticker field: %s", text[:200])
            return None
        return data
    except json.JSONDecodeError as exc:
        log.warning("ChatGPT returned invalid JSON for %s: %s — text: %s", symbol, exc, text[:300])
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("ChatGPT stock lookup failed for %s: %s", symbol, exc)
        return None


def _ai_stock_data(symbol: str) -> dict[str, Any] | None:
    """Route to the configured AI provider with DynamoDB cache-aside.

    Checks the DynamoDB cache first. If a cached record exists and is newer
    than CACHE_TTL_SECONDS, returns it without calling the AI provider.
    Otherwise calls the provider and stores the result in the cache.
    """
    cache = StockCache("ai")
    cached = cache.get(symbol)
    if cached is not None:
        log.info("Cache hit for %s (DynamoDB)", symbol)
        return cached

    if AI_PROVIDER == "gemini":
        data = _gemini_stock_data(symbol)
    elif AI_PROVIDER == "chatgpt":
        data = _chatgpt_stock_data(symbol)
    else:
        data = _claude_stock_data(symbol)

    if data is not None:
        cache.put(symbol, data)
    return data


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


@app.get("/api/claude/stock/{symbol}", response_model=dict[str, Any])
def claude_stock(symbol: str) -> dict[str, Any]:
    """Get stock data from Claude via the prompt-file lookup.

    Requires ANTHROPIC_API_KEY in backend/.env and a prompt file at
    backend/app/claude-prompts/stock-price.md with a {TICKER} placeholder.
    Returns Claude's parsed JSON response directly.
    """
    data = _claude_stock_data(symbol.upper())
    if data is None:
        raise HTTPException(
            status_code=503,
            detail="Claude stock lookup unavailable. Check ANTHROPIC_API_KEY and claude-prompts/stock-price.md.",
        )
    return data


@app.get("/api/gemini/stock/{symbol}", response_model=dict[str, Any])
def gemini_stock(symbol: str) -> dict[str, Any]:
    """Get stock data from Gemini using the same prompt file format.

    Requires GEMINI_API_KEY in backend/.env.
    """
    data = _gemini_stock_data(symbol.upper())
    if data is None:
        raise HTTPException(
            status_code=503,
            detail="Gemini stock lookup unavailable. Check GEMINI_API_KEY and prompt file.",
        )
    return data


@app.get("/api/chatgpt/stock/{symbol}", response_model=dict[str, Any])
def chatgpt_stock(symbol: str) -> dict[str, Any]:
    """Get stock data from ChatGPT using the same prompt file format.

    Requires CHATGPT_API_KEY in backend/.env.
    """
    data = _chatgpt_stock_data(symbol.upper())
    if data is None:
        raise HTTPException(
            status_code=503,
            detail="ChatGPT stock lookup unavailable. Check CHATGPT_API_KEY and prompt file.",
        )
    return data


@app.get("/api/ai/stock/{symbol}", response_model=dict[str, Any])
def ai_stock(symbol: str) -> dict[str, Any]:
    """Get stock data from whichever AI provider is configured via AI_PROVIDER.

    AI_PROVIDER=claude (default), AI_PROVIDER=gemini, or AI_PROVIDER=chatgpt.
    Switch by editing AI_PROVIDER in backend/.env and restarting the server.
    """
    data = _ai_stock_data(symbol.upper())
    if data is None:
        raise HTTPException(
            status_code=503,
            detail=f"AI stock lookup unavailable for provider '{AI_PROVIDER}'. Check API key and prompt file.",
        )
    return data


@app.get("/api/ai/provider")
def ai_provider_info() -> dict[str, Any]:
    """Report which AI provider is currently configured."""
    return {
        "provider": AI_PROVIDER,
        "claude_configured": _claude_client is not None,
        "gemini_configured": _gemini_model is not None,
        "chatgpt_configured": _openai_client is not None,
    }


@app.get("/api/stocks/{symbol}", response_model=QuoteResponse)
def get_stock(symbol: str) -> QuoteResponse:
    return QuoteResponse(**get_quote(symbol.upper()))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
