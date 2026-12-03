function numericSetting(
  name: string,
  fallback: number,
  minimum: number,
  maximum: number
): number {
  const raw = process.env[name];
  if (!raw?.trim()) {
    return fallback;
  }

  const value = Number(raw);
  if (!Number.isFinite(value) || value < minimum || value > maximum) {
    throw new Error(`${name} must be a number between ${minimum} and ${maximum}.`);
  }
  return value;
}

function booleanSetting(name: string, fallback: boolean): boolean {
  const raw = process.env[name]?.trim().toLowerCase();
  if (!raw) {
    return fallback;
  }
  if (raw === "true") {
    return true;
  }
  if (raw === "false") {
    return false;
  }
  throw new Error(`${name} must be "true" or "false".`);
}

function integerSetting(
  name: string,
  fallback: number,
  minimum: number,
  maximum: number
): number {
  const value = numericSetting(name, fallback, minimum, maximum);
  if (!Number.isInteger(value)) {
    throw new Error(`${name} must be an integer.`);
  }
  return value;
}

export const paperTradingConfig = {
  startingCapital: numericSetting("PAPER_STARTING_CAPITAL", 100000, 1, 1_000_000_000),
  maxDailyLossPercent: numericSetting("PAPER_MAX_DAILY_LOSS_PERCENT", 2.5, 0.1, 100),
  maxPositionValuePercent: numericSetting("PAPER_MAX_POSITION_VALUE_PERCENT", 25, 1, 100),
  maxOpenPositions: integerSetting("PAPER_MAX_OPEN_POSITIONS", 3, 1, 100),
  maxPositionQuantity: integerSetting("PAPER_MAX_POSITION_QUANTITY", 100, 1, 1_000_000),
  slippagePercent: numericSetting("PAPER_SLIPPAGE_PERCENT", 0.05, 0, 10),
  brokeragePerOrder: numericSetting("PAPER_BROKERAGE_PER_ORDER", 20, 0, 10_000),
  brokeragePercent: numericSetting("PAPER_BROKERAGE_PERCENT", 0.03, 0, 100),
  exchangeTransactionPercent: numericSetting(
    "PAPER_EXCHANGE_TRANSACTION_PERCENT",
    0.003,
    0,
    100
  ),
  sttSellPercent: numericSetting("PAPER_STT_SELL_PERCENT", 0.025, 0, 100),
  stampDutyBuyPercent: numericSetting("PAPER_STAMP_DUTY_BUY_PERCENT", 0.003, 0, 100),
  gstPercent: numericSetting("PAPER_GST_PERCENT", 18, 0, 100),
  sebiFeePerCrore: numericSetting("PAPER_SEBI_FEE_PER_CRORE", 10, 0, 100_000),
  schedulerIntervalMs: integerSetting("PAPER_SCHEDULER_INTERVAL_MS", 2000, 250, 60_000),
  enforceMarketHours: booleanSetting("PAPER_ENFORCE_MARKET_HOURS", true),
};

export type PaperTradingConfig = typeof paperTradingConfig;
