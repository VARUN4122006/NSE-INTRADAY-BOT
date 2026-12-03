import prisma from "../../lib/prisma.js";
import type {
  MarketCandle,
  MarketCandleCreateInput,
} from "./market-history.types.js";

export class MarketHistoryRepository {
  async getHistory(symbol: string, limit: number): Promise<MarketCandle[]> {
    return prisma.marketCandle.findMany({
      where: {
        symbol: symbol.toUpperCase(),
      },
      orderBy: {
        timestamp: "desc",
      },
      take: limit,
    });
  }

  async createCandle(
    data: MarketCandleCreateInput
  ): Promise<MarketCandle> {
    return prisma.marketCandle.create({
      data,
    });
  }

  async createManyCandles(
    data: MarketCandleCreateInput[]
  ): Promise<number> {
    const result = await prisma.marketCandle.createMany({
      data,
      skipDuplicates: true,
    });

    return result.count;
  }
}
