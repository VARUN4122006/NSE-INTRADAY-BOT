import { MarketQuote } from "./market.types.js";
import { MarketRepository } from "./market.repository.js";

const marketRepository = new MarketRepository();

export class MarketService {
  private calculateChangePercent(price: number, change: number): number {
    const previousClose = price - change;
    if (previousClose === 0) {
      return 0;
    }

    return Number(((change / previousClose) * 100).toFixed(2));
  }

  getQuote(symbol: string): MarketQuote {
    if (!symbol || typeof symbol !== "string") {
      throw { status: 400, message: "Invalid symbol" };
    }

    const quote = marketRepository.getQuote(symbol);
    if (!quote) {
      throw { status: 404, message: `Market quote not found for symbol ${symbol}` };
    }

    return {
      ...quote,
      changePercent: this.calculateChangePercent(quote.price, quote.change),
      source: marketRepository.getQuoteSource(symbol),
    };
  }

  getAllQuotes(): MarketQuote[] {
    return marketRepository.getAllQuotes().map((quote) => ({
      ...quote,
      changePercent: this.calculateChangePercent(quote.price, quote.change),
      source: marketRepository.getQuoteSource(quote.symbol),
    }));
  }

  upsertLiveQuote(
    symbol: string,
    price: number,
    change: number,
    source: "LIVE" | "DELAYED" | "CLOSED" | "MOCK"
  ) {
    marketRepository.upsertLiveQuote(symbol, price, change, source);
    return this.getQuote(symbol);
  }

}
