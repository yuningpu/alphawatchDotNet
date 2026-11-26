# Alpha Watch

A stock watchlist tracker with a **FastAPI** backend and **Angular** frontend. Track your favorite tickers, see live prices, price changes, and company names — all updating automatically.

## Project Structure

```
AlphaWatch/
├── backend/               # FastAPI (Python 3.12)
│   ├── app/main.py        # FastAPI application + quote service
│   ├── requirements.txt
│   └── watchlist.json     # persisted watchlist (auto-created)
├── frontend/              # Angular 22 standalone components
│   ├── src/app/
│   │   ├── app.ts         # root component
│   │   ├── watchlist/     # watchlist UI (add/remove/list tickers)
│   │   ├── stock-card/    # individual ticker card with sparkline
│   │   ├── models/stock.ts
│   │   └── services/stock.service.ts
│   ├── proxy.conf.json    # forwards /api → localhost:8000
│   ├── angular.json
│   ├── package.json
│   └── tsconfig.json
└── README.md
```

## Prerequisites

- **Python 3.12+** — install from python.org or `winget install Python.Python.3.12`
- **Node.js 18+** — already installed on this machine (v24)

## Backend Setup

```powershell
# Create and activate the virtual environment
cd backend
python -m venv .venv
.\.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run the API server (port 8000)
python -m uvicorn app.main:app --reload --port 8000
```

Endpoints:
- `GET /api/health` — health check
- `GET /api/watchlist` — all watched tickers with live quotes
- `POST /api/watchlist` `{ "symbol": "AAPL" }` — add a ticker
- `DELETE /api/watchlist/{symbol}` — remove a ticker
- `GET /api/stocks/{symbol}` — single stock quote

Quotes come from **yfinance** (Yahoo Finance) when available, falling back to deterministic mock data when offline.

## Frontend Setup

```powershell
cd frontend
npm install

# Start the dev server (port 4200, proxies /api to backend:8000)
npm start
```

Open **http://localhost:4200** in your browser. Add ticker symbols (e.g. AAPL, MSFT, NVDA) to track them. Quotes refresh every 30 seconds automatically.

## Running Both Together

1. Start the backend:
   ```powershell
   cd backend && .\.venv\Scripts\activate && python -m uvicorn app.main:app --reload --port 8000
   ```
2. Start the frontend:
   ```powershell
   cd frontend && npm start
   ```
3. Open http://localhost:4200

## Tech Stack

- **Backend:** FastAPI, Uvicorn, Pydantic, yfinance
- **Frontend:** Angular 22 (standalone), RxJS, TypeScript
- **Communication:** REST JSON API with CORS enabled for localhost:4200

## License
MIT