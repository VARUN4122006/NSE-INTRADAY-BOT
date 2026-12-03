import { Response, NextFunction } from "express";
import { AuthRequest } from "../../middleware/auth.middleware.js";
import { WalletService } from "./wallet.service.js";

const walletService = new WalletService();

export class WalletController {
  getWallet = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {
    try {
      const wallet = await walletService.getWallet(req.userId!);

      return res.status(200).json({
        success: true,
        message: "Wallet fetched successfully",
        data: wallet,
      });
    } catch (error) {
      next(error);
    }
  };

  getHistory = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {
    try {
      const transactions = await walletService.getHistory(req.userId!);

      return res.status(200).json({
        success: true,
        message: "Wallet history fetched successfully",
        data: transactions,
      });
    } catch (error) {
      next(error);
    }
  };
}