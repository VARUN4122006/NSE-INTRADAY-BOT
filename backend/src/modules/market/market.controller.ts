import { Request, Response, NextFunction } from "express";
import { z } from "zod";
import { MarketService } from "./market.service.js";

const marketService = new MarketService();
const liveQuotesSchema = z.object({
  data: z.array(z.object({
    symbol: z.string().min(1),
    price: z.number().positive(),
    change: z.number(),
    changePercent: z.number(),
    source: z.enum(["LIVE", "DELAYED", "CLOSED", "MOCK"]),
  })),
});

export class MarketController {
  getQuote = (req: Request, res: Response, next: NextFunction) => {
    try {
      const symbol = String(req.params.symbol).toUpperCase();
      const data = marketService.getQuote(symbol);

      return res.status(200).json({
        success: true,
        message: "Market quote fetched successfully",
        data,
      });
    } catch (error) {
      next(error);
    }
  };

  getQuotes = async (req: Request, res: Response, next: NextFunction) => {
    try {
      const mlServiceUrl = (process.env.ML_SERVICE_URL || "http://localhost:8000").replace(/\/$/, "");
      let upstream: globalThis.Response;
      try {
        upstream = await fetch(`${mlServiceUrl}/market/quotes`, {
          signal: AbortSignal.timeout(8_000),
        });
      } catch (error) {
        console.error("Market-data service request failed:", error instanceof Error ? error.name : "UnknownError");
        return res.status(503).json({
          success: false,
          message: "Live market-data service is unavailable.",
        });
      }

      const payload: unknown = await upstream.json().catch(() => null);
      if (!upstream.ok) {
        const detail = z.object({ detail: z.string() }).safeParse(payload);
        return res.status(503).json({
          success: false,
          message: detail.success ? detail.data.detail : "Groww market data is unavailable.",
        });
      }

      const parsed = liveQuotesSchema.safeParse(payload);
      if (!parsed.success || parsed.data.data.length === 0) {
        return res.status(502).json({
          success: false,
          message: "Market-data service returned no valid quotes.",
        });
      }

      const data = parsed.data.data.map((quote) =>
        marketService.upsertLiveQuote(
          quote.symbol,
          quote.price,
          quote.change,
          quote.source
        )
      );

      return res.status(200).json({
        success: true,
        message: "Market quotes fetched successfully",
        data,
      });
    } catch (error) {
      next(error);
    }
  };

}
