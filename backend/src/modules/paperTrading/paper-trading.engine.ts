import type { OrderSide, OrderType } from "@prisma/client";
import type { PaperTradingConfig } from "./paper-trading.config.js";

export type ChargeConfig = Pick<
  PaperTradingConfig,
  | "brokeragePerOrder"
  | "brokeragePercent"
  | "exchangeTransactionPercent"
  | "sebiFeePerCrore"
  | "sttSellPercent"
  | "stampDutyBuyPercent"
  | "gstPercent"
>;

export type ChargeBreakdown = {
  brokerage: number;
  exchange: number;
  sebi: number;
  stt: number;
  stampDuty: number;
  gst: number;
  total: number;
};

export function roundMoney(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

export function calculateCharges(
  notional: number,
  side: OrderSide,
  config: ChargeConfig
): ChargeBreakdown {
  const brokerage = Math.min(
    config.brokeragePerOrder,
    (notional * config.brokeragePercent) / 100
  );
  const exchange = (notional * config.exchangeTransactionPercent) / 100;
  const sebi = (notional * config.sebiFeePerCrore) / 10_000_000;
  const stt = side === "SELL" ? (notional * config.sttSellPercent) / 100 : 0;
  const stampDuty = side === "BUY" ? (notional * config.stampDutyBuyPercent) / 100 : 0;
  const gst = ((brokerage + exchange + sebi) * config.gstPercent) / 100;
  const rounded = {
    brokerage: roundMoney(brokerage),
    exchange: roundMoney(exchange),
    sebi: roundMoney(sebi),
    stt: roundMoney(stt),
    stampDuty: roundMoney(stampDuty),
    gst: roundMoney(gst),
  };

  return {
    ...rounded,
    total: roundMoney(
      rounded.brokerage +
        rounded.exchange +
        rounded.sebi +
        rounded.stt +
        rounded.stampDuty +
        rounded.gst
    ),
  };
}

export function applySlippage(
  quotePrice: number,
  side: OrderSide,
  slippagePercent: number
): number {
  const factor = 1 + (side === "BUY" ? 1 : -1) * (slippagePercent / 100);
  return roundMoney(quotePrice * factor);
}

export function resolveFillPrice(
  quotePrice: number,
  side: OrderSide,
  orderType: OrderType,
  limitPrice: number | null,
  slippagePercent: number
): number | null {
  const slippedPrice = applySlippage(quotePrice, side, slippagePercent);
  if (orderType === "MARKET") {
    return slippedPrice;
  }
  if (limitPrice === null) {
    throw new Error("A limit price is required for LIMIT orders.");
  }

  const marketable =
    side === "BUY" ? slippedPrice <= limitPrice : slippedPrice >= limitPrice;
  if (!marketable) {
    return null;
  }

  return side === "BUY"
    ? Math.min(slippedPrice, limitPrice)
    : Math.max(slippedPrice, limitPrice);
}

export function calculateUnrealizedPnL(
  quantity: number,
  entryPrice: number,
  currentPrice: number
): number {
  return roundMoney(quantity * (currentPrice - entryPrice));
}

export function hasBuyingPower(
  availableBalance: number,
  notional: number,
  charges: number
): boolean {
  return availableBalance >= roundMoney(notional + charges);
}

export function hasPositionCapacity(input: {
  startingCapital: number;
  maxPositionValuePercent: number;
  maxOpenPositions: number;
  maxPositionQuantity: number;
  openPositionCount: number;
  currentQuantity: number;
  addedQuantity: number;
  price: number;
  hasExistingPosition: boolean;
}): boolean {
  const nextQuantity = input.currentQuantity + input.addedQuantity;
  const nextValue = roundMoney(nextQuantity * input.price);
  return (
    input.addedQuantity > 0 &&
    nextQuantity <= input.maxPositionQuantity &&
    (input.hasExistingPosition || input.openPositionCount < input.maxOpenPositions) &&
    nextValue <= (input.startingCapital * input.maxPositionValuePercent) / 100
  );
}

export function hasReachedDailyLossLimit(
  startingCapital: number,
  maxDailyLossPercent: number,
  dayRealizedPnL: number,
  unrealizedPnL: number
): boolean {
  const maximumLoss = (startingCapital * maxDailyLossPercent) / 100;
  return dayRealizedPnL + unrealizedPnL <= -maximumLoss;
}

export function isProtectivePriceTriggered(
  currentPrice: number,
  stopLoss: number | null,
  target: number | null
): "STOP_LOSS" | "TARGET" | null {
  if (stopLoss !== null && currentPrice <= stopLoss) {
    return "STOP_LOSS";
  }
  if (target !== null && currentPrice >= target) {
    return "TARGET";
  }
  return null;
}
