import { z } from "zod";

const orderFields = {
  symbol: z
    .string()
    .trim()
    .min(1, "Symbol is required")
    .max(50)
    .transform((value) => value.toUpperCase()),
  quantity: z.number().int().positive("Quantity must be greater than 0"),
  orderType: z.enum(["MARKET", "LIMIT"]).default("MARKET"),
  limitPrice: z.number().positive().optional(),
  stopLoss: z.number().positive().optional(),
  target: z.number().positive().optional(),
};

const makeSideSchema = <Side extends "BUY" | "SELL">(side: Side) =>
  z.object({
    ...orderFields,
    side: z.literal(side).optional(),
  }).superRefine((value, context) => {
    if (value.orderType === "LIMIT" && value.limitPrice === undefined) {
      context.addIssue({
        code: "custom",
        message: "Limit orders require limitPrice.",
        path: ["limitPrice"],
      });
    }
    if (value.orderType === "MARKET" && value.limitPrice !== undefined) {
      context.addIssue({
        code: "custom",
        message: "limitPrice is only valid for LIMIT orders.",
        path: ["limitPrice"],
      });
    }
    if (side === "SELL" && (value.stopLoss !== undefined || value.target !== undefined)) {
      context.addIssue({
        code: "custom",
        message: "Stop loss and target are supported on BUY entries only.",
        path: ["side"],
      });
    }
  });

export const buyOrderSchema = makeSideSchema("BUY");
export const sellOrderSchema = makeSideSchema("SELL");