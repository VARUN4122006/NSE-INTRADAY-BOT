import { OrderRepository } from "./order.repository.js";

export class OrderService {

  private orderRepository = new OrderRepository();

  async buy(
    userId: string,
    data: {
      symbol: string;
      quantity: number;
      orderType: "MARKET" | "LIMIT";
      limitPrice?: number;
      stopLoss?: number;
      target?: number;
    }
  ) {

    return this.orderRepository.createBuyOrder(
      userId,
      data.symbol,
      data.quantity,
      data.orderType,
      data.limitPrice,
      data.stopLoss,
      data.target
    );
  }
  async sell(
  userId: string,
  data: {
    symbol: string;
    quantity: number;
    orderType: "MARKET" | "LIMIT";
    limitPrice?: number;
  }
) {

  return this.orderRepository.createSellOrder(
    userId,
    data.symbol,
    data.quantity,
  data.orderType,
  data.limitPrice
  );
}
}