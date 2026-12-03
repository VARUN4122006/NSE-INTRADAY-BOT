CREATE TYPE "SignalAction" AS ENUM ('BUY', 'SELL', 'EXIT', 'HOLD');

CREATE TABLE "TradingSignal" (
    "id" TEXT NOT NULL,
    "userId" TEXT NOT NULL,
    "strategy" TEXT NOT NULL,
    "symbol" TEXT NOT NULL,
    "action" "SignalAction" NOT NULL,
    "reason" TEXT NOT NULL,
    "confidence" DOUBLE PRECISION NOT NULL DEFAULT 0,
    "executed" BOOLEAN NOT NULL DEFAULT false,
    "paperOrderId" TEXT,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "TradingSignal_pkey" PRIMARY KEY ("id")
);

CREATE INDEX "TradingSignal_userId_createdAt_idx"
ON "TradingSignal"("userId", "createdAt");

CREATE INDEX "TradingSignal_symbol_createdAt_idx"
ON "TradingSignal"("symbol", "createdAt");

ALTER TABLE "TradingSignal"
ADD CONSTRAINT "TradingSignal_userId_fkey"
FOREIGN KEY ("userId") REFERENCES "User"("id")
ON DELETE CASCADE ON UPDATE CASCADE;
