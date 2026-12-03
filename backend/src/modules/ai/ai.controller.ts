import { Request, Response, NextFunction } from "express";
import { MarketConditionService } from "./market-condition.service.js";

const marketConditionService = new MarketConditionService();

export class AIController {
  async getMarketConditions(req: Request, res: Response, next: NextFunction): Promise<void> {
    try {
      const date = req.query.date as string | undefined;
      const conditions = await marketConditionService.getConditionsForDate(date);
      res.json({
        success: true,
        date: date || new Date().toISOString().split("T")[0],
        conditions,
      });
    } catch (error) {
      next(error);
    }
  }

  async getEconomicCalendar(req: Request, res: Response, next: NextFunction): Promise<void> {
    try {
      const calendar = await marketConditionService.getEconomicCalendar();
      res.json({
        success: true,
        ...calendar,
      });
    } catch (error) {
      next(error);
    }
  }

  async getMarketTrend(req: Request, res: Response, next: NextFunction): Promise<void> {
    try {
      const trend = await marketConditionService.getMarketTrend();
      res.json({
        success: true,
        ...trend,
      });
    } catch (error) {
      next(error);
    }
  }
}
