import {
  Request,
  Response,
  NextFunction,
} from "express";

import { AuthRequest } from "../../middleware/auth.middleware.js";

import { buyOrderSchema,sellOrderSchema } from "./order.validator.js";

import { OrderService } from "./order.service.js";

const orderService = new OrderService();

export class OrderController {

  buy = async (
    req: AuthRequest,
    res: Response,
    next: NextFunction
  ) => {

    try {

      const data = buyOrderSchema.parse(req.body);

      const result = await orderService.buy(
        req.userId!,
        data
      );

      return res.status(201).json({
        success: true,
        message: result.order.status === "PENDING"
          ? "Paper limit order accepted."
          : "Paper buy order filled.",
        data: {
          order: result.order,
          position: result.position,
          trade: result.trade,
          wallet: {
            balance: result.wallet.balance,
          },
        },
      });

    } catch (error) {

      next(error);

    }
  };
  sell = async (
  req: AuthRequest,
  res: Response,
  next: NextFunction
) => {

  try {

    const data = sellOrderSchema.parse(req.body);

    const result = await orderService.sell(
      req.userId!,
      data
    );

    return res.status(201).json({
      success: true,
      message: result.order.status === "PENDING"
        ? "Paper limit order accepted."
        : "Paper sell order filled.",
      data: {
        order: result.order,
        trade: result.trade,
        position: result.position,
        wallet: {
          balance: result.wallet.balance,
        },
      },
    });

  } catch (error) {

    next(error);

  }
};
}