import { MarketQuote } from "./market.types.js";

const mockMarketData: Record<
  string,
  Omit<MarketQuote, "changePercent" | "source">
> = {
  TCS: { symbol: "TCS", price: 3200, change: 25 },
  RELIANCE: { symbol: "RELIANCE", price: 2500, change: -15 },
  INFY: { symbol: "INFY", price: 1450, change: 10 },
  HDFCBANK: { symbol: "HDFCBANK", price: 1500, change: 12 },
  ICICIBANK: { symbol: "ICICIBANK", price: 1050, change: -8 },
};

export class MarketRepository {
  private readonly liveQuotes = new Map<string, {
    symbol: string;
    price: number;
    change: number;
    source: "LIVE" | "DELAYED" | "CLOSED" | "MOCK";
  }>();

  getQuote(symbol: string): Omit<MarketQuote, "changePercent" | "source"> | null {
    const normalizedSymbol = symbol.toUpperCase();
    const liveQuote = this.liveQuotes.get(normalizedSymbol);
    if (liveQuote) {
      return {
        symbol: liveQuote.symbol,
        price: liveQuote.price,
        change: liveQuote.change,
      };
    }
    return mockMarketData[normalizedSymbol] ?? null;
  }

  getAllQuotes(): Array<Omit<MarketQuote, "changePercent" | "source">> {
    const quotes = new Map(
      Object.entries(mockMarketData).map(([symbol, quote]) => [symbol, quote])
    );
    for (const [symbol, quote] of this.liveQuotes) {
      quotes.set(symbol, {
        symbol: quote.symbol,
        price: quote.price,
        change: quote.change,
      });
    }
    return [...quotes.values()];
  }

  upsertLiveQuote(
    symbol: string,
    price: number,
    change: number,
    source: "LIVE" | "DELAYED" | "CLOSED" | "MOCK"
  ): void {
    if (!Number.isFinite(price) || price <= 0) {
      throw { status: 400, message: "Live quote price must be positive" };
    }
    const normalizedSymbol = symbol.trim().toUpperCase();
    this.liveQuotes.set(normalizedSymbol, {
      symbol: normalizedSymbol,
      price,
      change: Number.isFinite(change) ? change : 0,
      source,
    });
  }

  getQuoteSource(symbol: string): "LIVE" | "DELAYED" | "CLOSED" | "MOCK" {
    return this.liveQuotes.get(symbol.toUpperCase())?.source ?? "MOCK";
  }
}
