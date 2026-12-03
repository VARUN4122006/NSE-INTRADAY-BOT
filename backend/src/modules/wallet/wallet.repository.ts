import prisma from "../../lib/prisma.js";
import { paperTradingConfig } from "../paperTrading/paper-trading.config.js";

export class WalletRepository {
  async findByUserId(userId: string) {
    return prisma.wallet.findUnique({
      where: {
        userId,
      },
    });
  }

  async create(userId: string) {
    return prisma.wallet.create({
      data: {
        userId,
        balance: paperTradingConfig.startingCapital,
        startingCapital: paperTradingConfig.startingCapital,
      },
    });
  }

  async getTransactions(walletId: string) {
    return prisma.transaction.findMany({
      where: {
        walletId,
      },
      orderBy: {
        createdAt: "desc",
      },
    });
  }
}