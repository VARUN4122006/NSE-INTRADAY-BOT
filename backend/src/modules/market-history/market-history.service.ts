import {
  MarketCandle,
  MarketCandleCreateInput,
} from "./market-history.types.js";
import { MarketHistoryRepository } from "./market-history.repository.js";

const DEFAULT_LIMIT = 50;
const MAX_LIMIT = 500;

const marketHistoryRepository = new MarketHistoryRepository();

export class MarketHistoryService {
  private validateSymbol(symbol: string) {
    if (!symbol || typeof symbol !== "string") {
      throw { status: 400, message: "Symbol is required" };
    }
  }

  private validateCandle(data: MarketCandleCreateInput) {
    const { open, high, low, close, volume } = data;

    if (open < 0 || high < 0 || low < 0 || close < 0 || volume < 0) {
      throw {
        status: 400,
        message: "OHLCV values must be greater than or equal to 0",
      };
    }

    if (high < open || high < close || high < low) {
      throw {
        status: 400,
        message: "High must be greater than or equal to open, close, and low",
      };
    }

    if (low > open || low > close || low > high) {
      throw {
        status: 400,
        message: "Low must be less than or equal to open, close, and high",
      };
    }
  }

  getHistory(symbol: string, limit?: number) {
    this.validateSymbol(symbol);

    const safeLimit = Number(limit ?? DEFAULT_LIMIT);
    if (Number.isNaN(safeLimit) || safeLimit <= 0) {
      throw { status: 400, message: "Limit must be a positive number" };
    }

    const normalizedLimit = Math.min(safeLimit, MAX_LIMIT);

    return marketHistoryRepository.getHistory(
      symbol.toUpperCase(),
      normalizedLimit
    );
  }

  async createCandle(
    symbol: string,
    data: Omit<MarketCandleCreateInput, "symbol">
  ): Promise<MarketCandle> {
    this.validateSymbol(symbol);

    const candle: MarketCandleCreateInput = {
      symbol: symbol.toUpperCase(),
      timestamp: data.timestamp,
      open: data.open,
      high: data.high,
      low: data.low,
      close: data.close,
      volume: data.volume,
    };

    this.validateCandle(candle);

    return marketHistoryRepository.createCandle(candle);
  }
}
