import { z } from "zod";

const symbol = z
  .string()
  .trim()
  .min(1, "Symbol is required")
  .max(50)
  .transform((value) => value.toUpperCase());

export const paperOrderSchema = z
  .object({
    symbol,
    side: z.enum(["BUY", "SELL"]),
    quantity: z.number().int().positive(),
    orderType: z.enum(["MARKET", "LIMIT"]).default("MARKET"),
    limitPrice: z.number().positive().optional(),
    stopLoss: z.number().positive().optional(),
    target: z.number().positive().optional(),
  })
  .superRefine((value, context) => {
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
  });

export const closePositionSchema = z.object({
  quantity: z.number().int().positive().optional(),
});

export const killSwitchSchema = z.object({
  enabled: z.boolean().default(true),
});

export const tradingSignalSchema = z.object({
  strategy: z.string().trim().min(1).max(100),
  symbol: z.string().trim().min(1).max(50).transform((value) => value.toUpperCase()),
  action: z.enum(["BUY", "SELL", "EXIT", "HOLD"]),
  reason: z.string().trim().min(1).max(2000),
  confidence: z.number().finite().min(0).max(1).default(0),
  executed: z.boolean().default(false),
  paperOrderId: z.string().trim().min(1).max(100).nullable().optional(),
});

