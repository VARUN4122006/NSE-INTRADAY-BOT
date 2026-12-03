import { PaperTradingService } from "../paperTrading/paper-trading.service.js";

export class OrderRepository {
  private readonly paperTradingService = new PaperTradingService();

  createBuyOrder(
    userId: string,
    symbol: string,
    quantity: number,
    orderType: "MARKET" | "LIMIT" = "MARKET",
    limitPrice?: number,
    stopLoss?: number,
    target?: number
  ) {
    return this.paperTradingService.placeOrder(userId, {
      symbol,
      side: "BUY",
      quantity,
      orderType,
      ...(limitPrice === undefined ? {} : { limitPrice }),
      ...(stopLoss === undefined ? {} : { stopLoss }),
      ...(target === undefined ? {} : { target }),
    });
  }

  createSellOrder(
    userId: string,
    symbol: string,
    quantity: number,
    orderType: "MARKET" | "LIMIT" = "MARKET",
    limitPrice?: number
  ) {
    return this.paperTradingService.placeOrder(userId, {
      symbol,
      side: "SELL",
      quantity,
      orderType,
      ...(limitPrice === undefined ? {} : { limitPrice }),
    });
  }
}
