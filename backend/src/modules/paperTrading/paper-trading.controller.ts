import type { NextFunction, Response } from "express";
import type { AuthRequest } from "../../middleware/auth.middleware.js";
import { PaperTradingService } from "./paper-trading.service.js";
import {
  closePositionSchema,
  killSwitchSchema,
  paperOrderSchema,
} from "./paper-trading.validator.js";
import { tradingSignalSchema } from "./paper-trading.validator.js";
import { z } from "zod";
import { MarketService } from "../market/market.service.js";

const paperTradingService = new PaperTradingService();
const marketService = new MarketService();

export class PaperTradingController {
  upsertQuote = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const input = z.object({
        symbol: z.string().trim().min(1).max(50),
        price: z.number().finite().positive(),
        change: z.number().finite().default(0),
        source: z.enum(["LIVE", "DELAYED", "CLOSED", "MOCK"]),
      }).parse(req.body);
      const quote = marketService.upsertLiveQuote(
        input.symbol,
        input.price,
        input.change,
        input.source
      );
      return res.status(200).json({ success: true, data: quote });
    } catch (error) {
      return next(error);
    }
  };
  getWallet = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const wallet = await paperTradingService.getWallet(req.userId!);
      return res.status(200).json({ success: true, data: wallet });
    } catch (error) {
      return next(error);
    }
  };

  getOrders = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const orders = await paperTradingService.getOrders(req.userId!);
      return res.status(200).json({ success: true, data: orders });
    } catch (error) {
      return next(error);
    }
  };

  getPositions = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const positions = await paperTradingService.getPositions(req.userId!);
      return res.status(200).json({ success: true, data: positions });
    } catch (error) {
      return next(error);
    }
  };

  getTrades = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const trades = await paperTradingService.getTrades(req.userId!);
      return res.status(200).json({ success: true, data: trades });
    } catch (error) {
      return next(error);
    }
  };

  getPnlHistory = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const history = await paperTradingService.getPnlHistory(req.userId!);
      return res.status(200).json({ success: true, data: history });
    } catch (error) {
      return next(error);
    }
  };

  getSignals = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const signals = await paperTradingService.getSignals(req.userId!);
      return res.status(200).json({ success: true, data: signals });
    } catch (error) {
      return next(error);
    }
  };

  recordSignal = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const input = tradingSignalSchema.parse(req.body);
      const signal = await paperTradingService.recordSignal(req.userId!, input);
      return res.status(201).json({ success: true, data: signal });
    } catch (error) {
      return next(error);
    }
  };

  placeOrder = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const input = paperOrderSchema.parse(req.body);
      const result = await paperTradingService.placeOrder(req.userId!, input);
      return res.status(201).json({
        success: true,
        message: result.order.status === "PENDING"
          ? "Paper limit order accepted and awaiting a marketable quote."
          : "Paper order filled.",
        data: result,
      });
    } catch (error) {
      return next(error);
    }
  };

  closePosition = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const { quantity } = closePositionSchema.parse(req.body ?? {});
      const result = await paperTradingService.closePosition(
        req.userId!,
        String(req.params.positionId),
        quantity
      );
      return res.status(200).json({
        success: true,
        message: "Paper position closed.",
        data: result,
      });
    } catch (error) {
      return next(error);
    }
  };

  cancelOrder = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const order = await paperTradingService.cancelOrder(
        req.userId!,
        String(req.params.orderId)
      );
      return res.status(200).json({ success: true, data: order });
    } catch (error) {
      return next(error);
    }
  };

  resetWallet = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const wallet = await paperTradingService.resetWallet(req.userId!);
      return res.status(200).json({
        success: true,
        message: "Paper wallet and its history have been reset.",
        data: wallet,
      });
    } catch (error) {
      return next(error);
    }
  };

  setKillSwitch = async (req: AuthRequest, res: Response, next: NextFunction) => {
    try {
      const { enabled } = killSwitchSchema.parse(req.body ?? {});
      const wallet = await paperTradingService.setKillSwitch(req.userId!, enabled);
      const tradingHalted = wallet.tradingHalted || wallet.riskHalted;
      return res.status(200).json({
        success: true,
        message: enabled
          ? "Paper trading kill switch enabled."
          : wallet.riskHalted
            ? "Manual kill switch disabled; daily risk halt remains active."
            : "Paper trading resumed.",
        data: {
          tradingHalted,
          manualKillSwitch: wallet.tradingHalted,
          dailyLossHalted: wallet.riskHalted,
        },
      });
    } catch (error) {
      return next(error);
    }
  };

  stream = async (req: AuthRequest, res: Response) => {
    res.status(200).set({
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "Content-Type": "text/event-stream",
      "X-Accel-Buffering": "no",
    });
    res.flushHeaders();
    res.write("retry: 3000\n\n");

    let active = true;
    let timer: NodeJS.Timeout | undefined;
    const userId = req.userId!;

    const send = async () => {
      if (!active) {
        return;
      }
      try {
        const state = await paperTradingService.getState(userId);
        res.write(`event: snapshot\ndata: ${JSON.stringify(state)}\n\n`);
      } catch {
        res.write('event: error\ndata: {"message":"Paper trading snapshot unavailable"}\n\n');
      }
      if (active) {
        timer = setTimeout(send, 2000);
      }
    };

    res.on("close", () => {
      active = false;
      if (timer) {
        clearTimeout(timer);
      }
    });
    await send();
  };
}
