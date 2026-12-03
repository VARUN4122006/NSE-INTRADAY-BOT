# Backend paper trading

The backend order routes now use a virtual Prisma ledger only. Prices come from
the existing backend quote table and each quote is returned with
`source: "MOCK"`. Phase 2 does not fetch live Groww prices; the read-only Python
market-data bridge is planned for Phase 3. No backend order path calls Groww.

## Setup

Apply the migration and generate the Prisma client:

```powershell
npx prisma migrate deploy
npx prisma generate
npm run type-check
npm test
```

The current defaults are documented in `.env.example`. The starting wallet is
₹100,000, the daily loss limit is 2.5% of starting capital, maximum position
value is 25% of starting capital, and at most three positions and 100 units
per symbol are allowed. Slippage, brokerage cap/rate, exchange charges, STT,
stamp duty, GST, SEBI fee, polling interval, and market-hours enforcement are
configurable there.

For an optional demo account and virtual wallet, set `PAPER_DEMO_EMAIL` and
`PAPER_DEMO_PASSWORD` yourself and run `npm run db:seed`. The seed script will
not use a built-in password.

## Paper API

All `/api/paper-trading` routes require a bearer access token:

- `GET /wallet`, `/orders`, `/positions`, `/trades`, `/pnl-history`
- `GET /events` streams wallet, order, position, trade, and PnL snapshots using SSE
- `POST /orders` accepts BUY/SELL and MARKET/LIMIT orders; execution prices
  are sourced by the backend and cannot be supplied by the client
- `DELETE /orders/:orderId` cancels a pending limit order
- `POST /positions/:positionId/close` closes all available units or the
  requested partial quantity
- `POST /reset-wallet` clears virtual orders, positions, trades, and wallet
  transactions, then restores starting capital
- `POST /kill-switch` enables or disables the manual entry halt; exits remain
  available, and a daily-risk halt remains active until the next IST day

Legacy `/api/orders/buy` and `/api/orders/sell` routes delegate to the same
paper engine. Market orders fill from the current `MOCK` quote plus adverse
slippage. Limit orders reserve buying power or position quantity and are
polled every two seconds until marketable. Each fill creates a `Trade` linked
to its `Order` and `Position`. Open positions are marked from quote polling,
stop loss/target levels trigger virtual exits, and the scheduler squares off
intraday positions at 15:15 IST.

The quote table accepts read-only Groww quote updates from the Phase 3 ML
bridge and labels those fills `LIVE`. Until the bridge pushes a symbol,
fixtures remain explicitly labeled `MOCK`. The dashboard must not claim live
data unless the quote source is `LIVE`.
