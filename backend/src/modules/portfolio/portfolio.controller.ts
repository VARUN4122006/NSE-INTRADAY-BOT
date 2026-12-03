import {
  Response,
  NextFunction,
} from "express";

import { AuthRequest } from "../../middleware/auth.middleware.js";

import { PortfolioService } from "./portfolio.service.js";

const portfolioService = new PortfolioService();

export class PortfolioController {

  getPortfolio = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {

    try {

      const portfolio =
        await portfolioService.getPortfolio(
          req.userId!
        );

      return res.status(200).json({
        success: true,
        message: "Portfolio fetched successfully",
        data: portfolio,
      });

    } catch (error) {
      next(error);
    }
  };

  getPositions = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {

    try {

      const positions =
        await portfolioService.getPositions(
          req.userId!
        );

      return res.status(200).json({
        success: true,
        data: positions,
      });

    } catch (error) {
      next(error);
    }
  };

  getTrades = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {

    try {

      const trades =
        await portfolioService.getTrades(
          req.userId!
        );

      return res.status(200).json({
        success: true,
        data: trades,
      });

    } catch (error) {
      next(error);
    }
  };
}