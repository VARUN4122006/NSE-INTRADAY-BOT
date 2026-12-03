import { WalletRepository } from "./wallet.repository.js";

export class WalletService {
  private walletRepository = new WalletRepository();

  async getWallet(userId: string) {
    const wallet = await this.walletRepository.findByUserId(userId);

    if (!wallet) {
      throw new Error("Wallet not found");
    }

    return {
      id: wallet.id,
      balance: wallet.balance,
      startingCapital: wallet.startingCapital,
      blockedMargin: wallet.blockedMargin,
      realizedPnL: wallet.realizedPnL,
      unrealizedPnL: wallet.unrealizedPnL,
      dayRealizedPnL: wallet.dayRealizedPnL,
      tradingHalted: wallet.tradingHalted || wallet.riskHalted,
      manualKillSwitch: wallet.tradingHalted,
      dailyLossHalted: wallet.riskHalted,
    };
  }

  async getHistory(userId: string) {
    const wallet = await this.walletRepository.findByUserId(userId);

    if (!wallet) {
      throw new Error("Wallet not found");
    }

    return this.walletRepository.getTransactions(wallet.id);
  }
}