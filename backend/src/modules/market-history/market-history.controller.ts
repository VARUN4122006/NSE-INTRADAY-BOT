import { Request, Response, NextFunction } from "express";
import { MarketHistoryService } from "./market-history.service.js";

const marketHistoryService = new MarketHistoryService();

export class MarketHistoryController {
  getHistory = async (
    req: Request,
    res: Response,
    next: NextFunction
  ) => {
    try {
      const symbol = String(req.params.symbol).toUpperCase();
      const limit = req.query.limit ? Number(req.query.limit) : undefined;

      const candles = await marketHistoryService.getHistory(symbol, limit);

      return res.status(200).json({
        success: true,
        message: "Market history fetched successfully",
        data: {
          symbol,
          candles,
        },
      });
    } catch (error) {
      next(error);
    }
  };

  createCandle = async (
    req: Request,
    res: Response,
    next: NextFunction
  ) => {
    try {
      const symbol = String(req.params.symbol).toUpperCase();
      const { timestamp, open, high, low, close, volume } = req.body;

      const candle = await marketHistoryService.createCandle(symbol, {
        timestamp: new Date(timestamp),
        open: Number(open),
        high: Number(high),
        low: Number(low),
        close: Number(close),
        volume: Number(volume),
      });

      return res.status(201).json({
        success: true,
        message: "Market candle created successfully",
        data: candle,
      });
    } catch (error) {
      next(error);
    }
  };
}
