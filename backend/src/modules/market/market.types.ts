export type MarketQuote = {
  symbol: string;
  price: number;
  change: number;
  changePercent: number;
  source: "LIVE" | "DELAYED" | "CLOSED" | "MOCK";
};
