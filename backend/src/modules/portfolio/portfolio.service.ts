import { PortfolioRepository } from "./portfolio.repository.js";

export class PortfolioService {
  private repository = new PortfolioRepository();

  async getPortfolio(userId: string) {
    const [
      positions,
      trades,
      wallet,
    ] = await Promise.all([
      this.repository.getOpenPositions(userId),
      this.repository.getTrades(userId),
      this.repository.getWallet(userId),
    ]);

    if (!wallet) {
      throw new Error("Wallet not found");
    }

    const realizedPnL = trades.reduce(
      (total, trade) => total + trade.profitLoss,
      0
    );


    const positionData = positions.map((position) => {
      const investedAmount =
        position.quantity * position.entryPrice;

      const currentValue =
        position.quantity * position.currentPrice;

      const unrealizedPnL =
        currentValue - investedAmount;

      return {
        ...position,

        investedAmount,
        currentValue,
        unrealizedPnL,
      };
    });

    const investedAmount = positionData.reduce(
      (total, position) =>
        total + position.investedAmount,
      0
    );

    const currentValue = positionData.reduce(
      (total, position) =>
        total + position.currentValue,
      0
    );

    const unrealizedPnL = positionData.reduce(
      (total, position) =>
        total + position.unrealizedPnL,
      0
    );

    const totalPnL =
      realizedPnL + unrealizedPnL;

 
    return {
      walletBalance: wallet.balance,
      startingCapital: wallet.startingCapital,
      blockedMargin: wallet.blockedMargin,

      investedAmount,

      currentValue,

      realizedPnL,

      unrealizedPnL,
      dayRealizedPnL: wallet.dayRealizedPnL,
      tradingHalted: wallet.tradingHalted || wallet.riskHalted,

      totalPnL,

      positions: positionData,

      trades,
    };
  }

  async getPositions(userId: string) {
    return this.repository.getOpenPositions(userId);
  }

  async getTrades(userId: string) {
    return this.repository.getTrades(userId);
  }
}