# Tradesim-AI

Tradesim-AI is a Groww market-data plus virtual paper-trading monorepo.
Groww is read-only in this system: it provides quotes, OHLC, instruments,
historical candles, and option-chain data. Every trade is recorded in the
Prisma paper ledger and uses virtual INR.

## Architecture

```mermaid
flowchart LR
  G[Groww market-data API] --> M[Python ML service]
  M -->|LIVE or MOCK quote bridge| B[TypeScript backend]
  M -->|Signals and backtests| B
  B -->|Prisma virtual ledger| DB[(PostgreSQL)]
  B -->|REST and SSE| F[Next.js dashboard]
  M -->|Health, signals, indicators| F
```

## Setup

Prerequisites:

- Node.js 20+
- PostgreSQL
- Python 3.10+ with the existing `ml-service/venv`

Copy each `.env.example` to `.env` and fill values only in local `.env` files.
Never commit `.env` files or credentials. The repository ignores root,
backend, ML, and frontend environment files.

Backend:

```powershell
cd "D:\trading bot\Tradesim-AI"
npm install
npm run db:setup
npm run dev:backend
```

Before `db:setup`, create a PostgreSQL database named `tradesim` (or update
`DATABASE_URL` in `backend/.env` to your database). The checked-in example
uses a placeholder password; replace it locally. Prisma commands run from the
repository root use the pinned backend Prisma 6 CLI and the schema under
`backend/prisma`.

ML service:

```powershell
cd ml-service
.\venv\Scripts\activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Frontend:

```powershell
cd frontend
npm run dev
```

Open `http://localhost:3000`. Sign in or create your backend account in
Settings; the dashboard stores the JWT in browser local storage and passes it
in memory to the ML runner when started. It is validated through the backend
profile endpoint and is not required in the ML `.env` for dashboard use.
`PAPER_SIGNAL_ONLY=true` keeps the ML runner in signal-only mode until
explicitly changed.

## Start everything on Windows

```powershell
.\start-all.bat
```

This opens separate backend, ML, and frontend terminals. Stop those terminals
to stop the stack.

## Groww authentication

Set `GROWW_API_KEY`, `GROWW_API_SECRET`, and `GROWW_AUTH_MODE` locally.
Supported modes are `api_key_secret` and `totp`; the code does not guess
between credential types. Generated SDK tokens remain in memory and are
not written to `.env`, logs, or files.

Set `market_data.mode: live` to poll Groww REST data or `mock` to replay
recent Groww historical candles. Live quote bridge failures are reported
as unavailable rather than silently converted into invented prices.
The dashboard quote endpoint proxies the ML service's Groww feed; a Groww
permission or authentication failure is shown as an unavailable-data error,
not as sample prices. `trading_flags.paper_trading: true` keeps execution
virtual and is independent of whether the market-data feed is live. When the
runner reports `CLOSED`, it waits for exchange hours and does not evaluate
signals.
The signed-in Portfolio tab also fetches live Groww holdings, positions, and
margin details as a read-only account snapshot; it keeps these separate from
the virtual paper wallet. Groww documents these calls in its
[Portfolio](https://groww.in/trade-api/docs/python-sdk/portfolio) and
[Margin](https://groww.in/trade-api/docs/python-sdk/margin) guides and requires
an active Trading API subscription. The dashboard does not place or modify
Groww orders.

## Paper trading safety

- Backend paper orders fill at configured/mock/live quote values plus slippage.
- Client payloads cannot override execution prices.
- The ML strategy runner sends only paper REST requests.
- Groww holdings, positions, and available margin are read-only dashboard data.
- Groww order placement, modification, cancellation, and order-book methods
  remain disabled. `GrowwOrderBlockedError` is raised before any mutation request.
- Paper mode must remain enabled for strategy execution.
- Do not set real broker credentials in frontend environment variables.

## Validation

Backend:

```powershell
cd backend
npm run type-check
npm test
npm run build
```

ML:

```powershell
cd ml-service
.\venv\Scripts\python.exe -m unittest discover -p "test*.py"
```

Frontend:

```powershell
cd frontend
npm run lint
npm run build
```

## Environment ports

| Service | Port | Important variables |
| --- | --- | --- |
| Backend | 5000 | `DATABASE_URL`, `JWT_SECRET`, `ML_SERVICE_URL`, `PAPER_*` |
| ML | 8000 | `GROWW_*`, `PAPER_SIGNAL_ONLY`, `ML_BACKEND_URL`, `ML_BACKEND_AUTH_TOKEN` |
| Frontend | 3000 | `NEXT_PUBLIC_BACKEND_URL`, `NEXT_PUBLIC_ML_URL` |

## Known limitations

- Database migrations require a reachable PostgreSQL instance.
- Backtest and live quote availability depend on Groww credentials and market
  instruments.
- The current dashboard chart is a visual candle placeholder until a
  candle-chart data series is connected.
- Option-chain rows depend on Groww instrument and quote availability.
