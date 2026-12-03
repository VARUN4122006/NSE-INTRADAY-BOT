import { MarketService } from "../market/market.service.js";
import {
  isProtectivePriceTriggered,
} from "./paper-trading.engine.js";
import {
  PaperTradingRepository,
  type PlacePaperOrderInput,
} from "./paper-trading.repository.js";
import { PaperTradingError } from "./paper-trading.errors.js";
import { paperTradingConfig } from "./paper-trading.config.js";

function istTime(date: Date) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const hour = Number(parts.find(({ type }) => type === "hour")?.value);
  const minute = Number(parts.find(({ type }) => type === "minute")?.value);
  const weekday = parts.find(({ type }) => type === "weekday")?.value;
  return { hour, minute, weekday };
}

function istDateKey(date: Date) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function isMarketOpen(date: Date) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const value = (type: string) => parts.find((part) => part.type === type)?.value;
  const weekday = value("weekday");
  const minutes = Number(value("hour")) * 60 + Number(value("minute"));
  return (
    weekday !== "Sat" &&
    weekday !== "Sun" &&
    minutes >= 9 * 60 + 15 &&
    minutes < 15 * 60 + 15
  );
}

export class PaperTradingService {
  private readonly repository = new PaperTradingRepository();
  private readonly market = new MarketService();

  async placeOrder(userId: string, input: PlacePaperOrderInput) {
    if (paperTradingConfig.enforceMarketHours && !isMarketOpen(new Date())) {
      throw new PaperTradingError(
        "Paper intraday orders are accepted only during NSE market hours (09:15–15:15 IST).",
        409
      );
    }
    const quote = this.market.getQuote(input.symbol);
    if (quote.source === "CLOSED" || quote.source === "DELAYED") {
      throw new PaperTradingError(
        `Paper order blocked because ${input.symbol} quote is ${quote.source.toLowerCase()}.`,
        409
      );
    }
    const referencePrice =
      input.orderType === "LIMIT" ? input.limitPrice! : quote.price;
    if (input.side === "BUY") {
      if (input.stopLoss !== undefined && input.stopLoss >= referencePrice) {
        throw new PaperTradingError("For a BUY, stop loss must be below the entry price.");
      }
      if (input.target !== undefined && input.target <= referencePrice) {
        throw new PaperTradingError("For a BUY, target must be above the entry price.");
      }
    } else if (input.stopLoss !== undefined || input.target !== undefined) {
      throw new PaperTradingError("Stop loss and target are supported on BUY entries only.");
    }

    return this.repository.placeOrder(userId, input, quote.price);
  }

  async closePosition(userId: string, positionId: string, quantity?: number) {
    const position = await this.repository.findOpenPosition(userId, positionId);
    if (!position) {
      throw new PaperTradingError("Open position not found.", 404);
    }
    const quote = this.market.getQuote(position.symbol);
    return this.repository.closePosition(
      userId,
      position.id,
      quantity ?? position.quantity - position.reservedQuantity,
      quote.price
    );
  }

  async processQuote(symbol: string, quotePrice: number) {
    await this.repository.refreshOpenPositionPrices(symbol, quotePrice);
    const positions = await this.repository.listAllOpenPositions();
    for (const position of positions) {
      if (position.symbol !== symbol) {
        continue;
      }
      const triggered = isProtectivePriceTriggered(
        quotePrice,
        position.stopLoss,
        position.target
      );
      const availableQuantity = position.quantity - position.reservedQuantity;
      if (triggered && availableQuantity > 0) {
        await this.repository.closePosition(
          position.userId,
          position.id,
          availableQuantity,
          quotePrice
        );
      }
    }
    await this.repository.processPendingOrders(symbol, quotePrice);
    await this.repository.refreshOpenPositionPrices(symbol, quotePrice);
  }

  async runMarketTick() {
    const now = new Date();
    if (isMarketOpen(now)) {
      const symbols = await this.repository.getMonitoredSymbols();
      for (const symbol of symbols) {
        const quote = this.market.getQuote(symbol);
        await this.processQuote(symbol, quote.price);
      }
    }

    const { hour, minute, weekday } = istTime(now);
    const afterCutoff =
      weekday !== "Sat" &&
      weekday !== "Sun" &&
      (hour > 15 || (hour === 15 && minute >= 15));
    const [pendingOrders, openPositions] = await Promise.all([
      this.repository.listAllPendingOrders(),
      this.repository.listAllOpenPositions(),
    ]);
    const today = istDateKey(now);
    const hasOvernightPosition = openPositions.some(
      (position) => istDateKey(position.createdAt) < today
    );
    const hasOvernightOrder = pendingOrders.some(
      (order) => istDateKey(order.createdAt) < today
    );
    if (!afterCutoff && !hasOvernightPosition && !hasOvernightOrder) {
      return;
    }

    for (const order of pendingOrders) {
      await this.repository.cancelOrder(order.userId, order.id);
    }
    for (const position of await this.repository.listAllOpenPositions()) {
      const available = position.quantity - position.reservedQuantity;
      if (available > 0) {
        const quote = this.market.getQuote(position.symbol);
        await this.repository.closePosition(
          position.userId,
          position.id,
          available,
          quote.price
        );
      }
    }
  }

  async getWallet(userId: string) {
    return this.repository.getWallet(userId);
  }

  async getOrders(userId: string) {
    return this.repository.listOrders(userId);
  }

  async getPositions(userId: string) {
    return this.repository.listPositions(userId);
  }

  async getTrades(userId: string) {
    return this.repository.listTrades(userId);
  }

  async getPnlHistory(userId: string) {
    return this.repository.getPnlHistory(userId);
  }

  async getSignals(userId: string) {
    return this.repository.listSignals(userId);
  }

  async recordSignal(
    userId: string,
    input: {
      strategy: string;
      symbol: string;
      action: "BUY" | "SELL" | "EXIT" | "HOLD";
      reason: string;
      confidence: number;
      executed: boolean;
      paperOrderId?: string | null;
    }
  ) {
    return this.repository.recordSignal(userId, input);
  }

  async getState(userId: string) {
    return this.repository.getPortfolioState(userId);
  }

  async getWalletHistory(userId: string) {
    return this.repository.getTransactions(userId);
  }

  async cancelOrder(userId: string, orderId: string) {
    return this.repository.cancelOrder(userId, orderId);
  }

  async resetWallet(userId: string) {
    return this.repository.resetWallet(userId);
  }

  async setKillSwitch(userId: string, enabled: boolean) {
    return this.repository.setKillSwitch(userId, enabled);
  }
}
