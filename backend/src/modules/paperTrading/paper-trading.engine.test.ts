import assert from "node:assert/strict";
import test from "node:test";
import {
  calculateCharges,
  calculateUnrealizedPnL,
  hasBuyingPower,
  hasPositionCapacity,
  hasReachedDailyLossLimit,
  isProtectivePriceTriggered,
  resolveFillPrice,
} from "./paper-trading.engine.js";
import { paperOrderSchema } from "./paper-trading.validator.js";
import { MarketService } from "../market/market.service.js";

const config = {
  brokeragePerOrder: 20,
  brokeragePercent: 0.03,
  exchangeTransactionPercent: 0.003,
  sebiFeePerCrore: 10,
  sttSellPercent: 0.025,
  stampDutyBuyPercent: 0.003,
  gstPercent: 18,
} satisfies import("./paper-trading.engine.js").ChargeConfig;

test("market fills apply adverse slippage and round to paise", () => {
  assert.equal(resolveFillPrice(100, "BUY", "MARKET", null, 0.05), 100.05);
  assert.equal(resolveFillPrice(100, "SELL", "MARKET", null, 0.05), 99.95);
});

test("limit orders remain pending unless the slipped quote crosses the limit", () => {
  assert.equal(resolveFillPrice(100, "BUY", "LIMIT", 100, 0.05), null);
  assert.equal(resolveFillPrice(100, "BUY", "LIMIT", 101, 0.05), 100.05);
  assert.equal(resolveFillPrice(100, "SELL", "LIMIT", 100, 0.05), null);
  assert.equal(resolveFillPrice(100, "SELL", "LIMIT", 99, 0.05), 99.95);
});

test("charges include brokerage, exchange levy, taxes, and GST", () => {
  const buy = calculateCharges(100_000, "BUY", config);
  const sell = calculateCharges(100_000, "SELL", config);

  assert.ok(buy.total > buy.brokerage);
  assert.ok(sell.stt > 0);
  assert.equal(buy.stt, 0);
  assert.ok(buy.stampDuty > 0);
  assert.equal(sell.stampDuty, 0);
});

test("unrealized PnL and protective triggers use long-position price direction", () => {
  assert.equal(calculateUnrealizedPnL(10, 100, 105), 50);
  assert.equal(isProtectivePriceTriggered(94, 95, 110), "STOP_LOSS");
  assert.equal(isProtectivePriceTriggered(111, 95, 110), "TARGET");
  assert.equal(isProtectivePriceTriggered(100, 95, 110), null);
});

test("buying power reserves notional plus fees", () => {
  assert.equal(hasBuyingPower(10_020, 10_000, 20), true);
  assert.equal(hasBuyingPower(10_019.99, 10_000, 20), false);
});

test("position limits enforce value, quantity, and open-position caps", () => {
  const base = {
    startingCapital: 100_000,
    maxPositionValuePercent: 25,
    maxOpenPositions: 3,
    maxPositionQuantity: 100,
    openPositionCount: 2,
    currentQuantity: 20,
    addedQuantity: 10,
    price: 500,
    hasExistingPosition: true,
  };
  assert.equal(hasPositionCapacity(base), true);
  assert.equal(hasPositionCapacity({ ...base, price: 900 }), false);
  assert.equal(hasPositionCapacity({ ...base, addedQuantity: 90 }), false);
  assert.equal(
    hasPositionCapacity({ ...base, hasExistingPosition: false, openPositionCount: 3 }),
    false
  );
});

test("daily risk limit combines realized and unrealized losses", () => {
  assert.equal(hasReachedDailyLossLimit(100_000, 2.5, -1_000, -1_500), true);
  assert.equal(hasReachedDailyLossLimit(100_000, 2.5, -1_000, -1_499), false);
});

test("order payload cannot override the quote price used by the paper engine", () => {
  const parsed = paperOrderSchema.parse({
    symbol: "tcs",
    side: "BUY",
    quantity: 1,
    price: 1,
  });
  assert.equal(parsed.symbol, "TCS");
  assert.equal("price" in parsed, false);
});

test("backend market quotes explicitly identify the current mock source", () => {
  assert.equal(new MarketService().getQuote("TCS").source, "MOCK");
});

test("backend live quote bridge changes the quote source for paper fills", () => {
  const market = new MarketService();
  const quote = market.upsertLiveQuote("NIFTY 50", 25100, 25, "LIVE");
  assert.equal(quote.source, "LIVE");
  assert.equal(market.getQuote("NIFTY 50").price, 25100);
});

test("backend preserves delayed/closed quote status instead of labeling it live", () => {
  const market = new MarketService();
  assert.equal(market.upsertLiveQuote("NIFTY BANK", 51000, 0, "CLOSED").source, "CLOSED");
  assert.equal(market.getQuote("NIFTY BANK").source, "CLOSED");
});
