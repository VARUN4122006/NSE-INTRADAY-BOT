import  prisma  from "../../lib/prisma.js";

export class PortfolioRepository {

  async getOpenPositions(userId: string) {
    return prisma.position.findMany({
      where: {
        userId,
        status: "OPEN",
      },
      orderBy: {
        createdAt: "desc",
      },
    });
  }

  async getTrades(userId: string) {
    return prisma.trade.findMany({
      where: {
        userId,
      },
      orderBy: {
        createdAt: "desc",
      },
    });
  }

  async getWallet(userId: string) {
    return prisma.wallet.findUnique({
      where: {
        userId,
      },
    });
  }
}