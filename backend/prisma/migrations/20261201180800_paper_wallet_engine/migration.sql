CREATE TYPE "OrderType" AS ENUM ('MARKET', 'LIMIT');
CREATE TYPE "ProductType" AS ENUM ('INTRADAY');

ALTER TABLE "Wallet"
ADD COLUMN "startingCapital" DOUBLE PRECISION NOT NULL DEFAULT 100000,
ADD COLUMN "blockedMargin" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "realizedPnL" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "unrealizedPnL" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "dayRealizedPnL" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "dayPnlDate" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
ADD COLUMN "tradingHalted" BOOLEAN NOT NULL DEFAULT false,
ADD COLUMN "riskHalted" BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE "Order"
ADD COLUMN "orderType" "OrderType" NOT NULL DEFAULT 'MARKET',
ADD COLUMN "product" "ProductType" NOT NULL DEFAULT 'INTRADAY',
ADD COLUMN "limitPrice" DOUBLE PRECISION,
ADD COLUMN "stopLoss" DOUBLE PRECISION,
ADD COLUMN "target" DOUBLE PRECISION,
ADD COLUMN "slippage" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "charges" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "positionId" TEXT;

ALTER TABLE "Position"
ADD COLUMN "reservedQuantity" INTEGER NOT NULL DEFAULT 0,
ADD COLUMN "margin" DOUBLE PRECISION NOT NULL DEFAULT 0,
ADD COLUMN "stopLoss" DOUBLE PRECISION,
ADD COLUMN "target" DOUBLE PRECISION;

UPDATE "Position"
SET "margin" = "quantity" * "entryPrice"
WHERE "status" = 'OPEN';

UPDATE "Wallet" AS w
SET "blockedMargin" = COALESCE(
  (SELECT SUM(p."margin") FROM "Position" AS p
   WHERE p."userId" = w."userId" AND p."status" = 'OPEN'),
  0
),
"unrealizedPnL" = COALESCE(
  (SELECT SUM((p."currentPrice" - p."entryPrice") * p."quantity")
   FROM "Position" AS p
   WHERE p."userId" = w."userId" AND p."status" = 'OPEN'),
  0
),
"realizedPnL" = COALESCE(
  (SELECT SUM(t."profitLoss") FROM "Trade" AS t
   WHERE t."userId" = w."userId"),
  0
);

INSERT INTO "Order" (
  "id", "symbol", "side", "orderType", "product", "quantity", "price",
  "totalAmount", "status", "userId", "positionId", "createdAt", "updatedAt"
)
SELECT
  'paper-reconciliation-' || p."id",
  p."symbol",
  'BUY',
  'MARKET',
  'INTRADAY',
  p."quantity",
  p."entryPrice",
  p."quantity" * p."entryPrice",
  'EXECUTED',
  p."userId",
  p."id",
  p."createdAt",
  CURRENT_TIMESTAMP
FROM "Position" AS p
WHERE p."status" = 'OPEN' AND p."orderId" IS NULL;

UPDATE "Position"
SET "orderId" = 'paper-reconciliation-' || "id"
WHERE "status" = 'OPEN' AND "orderId" IS NULL;

UPDATE "Order" AS o
SET "positionId" = p."id"
FROM "Position" AS p
WHERE p."orderId" = o."id";

ALTER TABLE "Trade"
ADD COLUMN "orderId" TEXT,
ADD COLUMN "positionId" TEXT,
ADD COLUMN "side" "OrderSide" NOT NULL DEFAULT 'SELL',
ADD COLUMN "price" DOUBLE PRECISION,
ADD COLUMN "charges" DOUBLE PRECISION NOT NULL DEFAULT 0;

INSERT INTO "Trade" (
  "id", "userId", "orderId", "positionId", "side", "price", "charges",
  "symbol", "quantity", "entryPrice", "exitPrice", "totalBuy", "totalSell",
  "profitLoss", "createdAt"
)
SELECT
  'paper-entry-reconciliation-' || p."id",
  p."userId",
  p."orderId",
  p."id",
  'BUY',
  p."entryPrice",
  0,
  p."symbol",
  p."quantity",
  p."entryPrice",
  p."entryPrice",
  p."quantity" * p."entryPrice",
  0,
  0,
  p."createdAt"
FROM "Position" AS p
WHERE p."status" = 'OPEN'
  AND NOT EXISTS (
    SELECT 1 FROM "Trade" AS t
    WHERE t."positionId" = p."id" AND t."side" = 'BUY'
  );

CREATE INDEX "Order_userId_status_idx" ON "Order"("userId", "status");
CREATE INDEX "Position_userId_status_idx" ON "Position"("userId", "status");
CREATE INDEX "Trade_userId_createdAt_idx" ON "Trade"("userId", "createdAt");

ALTER TABLE "Order"
ADD CONSTRAINT "Order_positionId_fkey"
FOREIGN KEY ("positionId") REFERENCES "Position"("id")
ON DELETE SET NULL ON UPDATE CASCADE;

ALTER TABLE "Trade"
ADD CONSTRAINT "Trade_orderId_fkey"
FOREIGN KEY ("orderId") REFERENCES "Order"("id")
ON DELETE SET NULL ON UPDATE CASCADE,
ADD CONSTRAINT "Trade_positionId_fkey"
FOREIGN KEY ("positionId") REFERENCES "Position"("id")
ON DELETE SET NULL ON UPDATE CASCADE;
