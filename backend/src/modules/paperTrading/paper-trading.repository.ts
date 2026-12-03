import { Prisma } from "@prisma/client";
import type { OrderSide, OrderType } from "@prisma/client";
import prisma from "../../lib/prisma.js";
import {
  applySlippage,
  calculateCharges,
  calculateUnrealizedPnL,
  hasBuyingPower,
  hasPositionCapacity,
  hasReachedDailyLossLimit,
  resolveFillPrice,
  roundMoney,
} from "./paper-trading.engine.js";
import { paperTradingConfig } from "./paper-trading.config.js";
import { PaperTradingError } from "./paper-trading.errors.js";

type Tx = Prisma.TransactionClient;
type TradingSignalDatabase = {
  create(args: {
    data: {
      userId: string;
      strategy: string;
      symbol: string;
      action: "BUY" | "SELL" | "EXIT" | "HOLD";
      reason: string;
      confidence: number;
      executed: boolean;
      paperOrderId?: string | null;
    };
  }): Promise<unknown>;
  findMany(args: {
    where: { userId: string };
    orderBy: { createdAt: "desc" };
    take: number;
  }): Promise<unknown[]>;
};
const tradingSignalDb = (
  prisma as typeof prisma & { tradingSignal: TradingSignalDatabase }
).tradingSignal;

async function serializable<T>(operation: (tx: Tx) => Promise<T>): Promise<T> {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await prisma.$transaction(operation, {
        isolationLevel: Prisma.TransactionIsolationLevel.Serializable,
      });
    } catch (error) {
      const retryable =
        error instanceof Prisma.PrismaClientKnownRequestError &&
        error.code === "P2034";
      if (!retryable || attempt === 2) {
        throw error;
      }
    }
  }
  throw new Error("Paper trading transaction retries were exhausted.");
}

export type PlacePaperOrderInput = {
  symbol: string;
  side: OrderSide;
  quantity: number;
  orderType: OrderType;
  limitPrice?: number;
  stopLoss?: number;
  target?: number;
};

function istDateKey(date: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(date);
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function istMidnight(date: Date): Date {
  return new Date(`${istDateKey(date)}T00:00:00.000+05:30`);
}

function transaction(
  tx: Tx,
  walletId: string,
  amount: number,
  type: "CREDIT" | "DEBIT",
  description: string
) {
  return tx.transaction.create({
    data: { walletId, amount: roundMoney(amount), type, description },
  });
}

async function getWalletForDay(tx: Tx, userId: string) {
  const now = new Date();
  const dayStart = istMidnight(now);
  let wallet = await tx.wallet.findUnique({ where: { userId } });

  if (!wallet) {
    wallet = await tx.wallet.create({
      data: {
        userId,
        balance: paperTradingConfig.startingCapital,
        startingCapital: paperTradingConfig.startingCapital,
        dayPnlDate: dayStart,
      },
    });
  } else if (istDateKey(wallet.dayPnlDate) !== istDateKey(now)) {
    wallet = await tx.wallet.update({
      where: { id: wallet.id },
      data: {
        dayRealizedPnL: 0,
        dayPnlDate: dayStart,
        riskHalted: false,
      },
    });
  }

  return wallet;
}

async function updateWalletPnl(tx: Tx, userId: string) {
  const [wallet, positions] = await Promise.all([
    tx.wallet.findUnique({ where: { userId } }),
    tx.position.findMany({
      where: { userId, status: "OPEN" },
      select: { quantity: true, entryPrice: true, currentPrice: true },
    }),
  ]);
  if (!wallet) {
    return;
  }

  const unrealizedPnL = roundMoney(
    positions.reduce(
      (sum, position) =>
        sum +
        calculateUnrealizedPnL(
          position.quantity,
          position.entryPrice,
          position.currentPrice
        ),
      0
    )
  );
  const riskHalted = hasReachedDailyLossLimit(
    wallet.startingCapital,
    paperTradingConfig.maxDailyLossPercent,
    wallet.dayRealizedPnL,
    unrealizedPnL
  )
      ? true
      : wallet.riskHalted;

  await tx.wallet.update({
    where: { id: wallet.id },
    data: { unrealizedPnL, riskHalted },
  });
}

async function checkBuyRisk(
  tx: Tx,
  userId: string,
  symbol: string,
  quantity: number,
  price: number,
  wallet: Awaited<ReturnType<typeof getWalletForDay>>
) {
  if (wallet.tradingHalted || wallet.riskHalted) {
    throw new PaperTradingError("Paper trading is halted for this wallet.", 409);
  }
  if (quantity > paperTradingConfig.maxPositionQuantity) {
    throw new PaperTradingError(
      `Quantity exceeds the configured maximum of ${paperTradingConfig.maxPositionQuantity}.`,
      422
    );
  }

  const positions = await tx.position.findMany({
    where: { userId, status: "OPEN" },
  });
  const currentPosition = positions.find((position) => position.symbol === symbol);
  if (!hasPositionCapacity({
    startingCapital: wallet.startingCapital,
    maxPositionValuePercent: paperTradingConfig.maxPositionValuePercent,
    maxOpenPositions: paperTradingConfig.maxOpenPositions,
    maxPositionQuantity: paperTradingConfig.maxPositionQuantity,
    openPositionCount: positions.length,
    currentQuantity: currentPosition?.quantity ?? 0,
    addedQuantity: quantity,
    price,
    hasExistingPosition: currentPosition !== undefined,
  })) {
    throw new PaperTradingError("Position exceeds configured quantity, value, or open-position limits.", 422);
  }

  if (hasReachedDailyLossLimit(
    wallet.startingCapital,
    paperTradingConfig.maxDailyLossPercent,
    wallet.dayRealizedPnL,
    wallet.unrealizedPnL
  )) {
    throw new PaperTradingError("Maximum daily loss reached; new entries are disabled.", 409);
  }
}

async function executeBuy(
  tx: Tx,
  userId: string,
  order: { id: string; symbol: string; quantity: number; totalAmount: number; charges: number },
  quotePrice: number,
  fillPrice: number,
  reserved: boolean,
  protections: { stopLoss?: number; target?: number }
) {
  const wallet = await getWalletForDay(tx, userId);
  const notional = roundMoney(order.quantity * fillPrice);
  const fees = calculateCharges(notional, "BUY", paperTradingConfig).total;
  const requiredCash = roundMoney(notional + fees);
  const existingPosition = await tx.position.findFirst({
    where: { userId, symbol: order.symbol, status: "OPEN" },
  });
  const nextQuantity = (existingPosition?.quantity ?? 0) + order.quantity;
  if (!hasPositionCapacity({
    startingCapital: wallet.startingCapital,
    maxPositionValuePercent: paperTradingConfig.maxPositionValuePercent,
    maxOpenPositions: paperTradingConfig.maxOpenPositions,
    maxPositionQuantity: paperTradingConfig.maxPositionQuantity,
    openPositionCount: await tx.position.count({
      where: { userId, status: "OPEN" },
    }),
    currentQuantity: existingPosition?.quantity ?? 0,
    addedQuantity: order.quantity,
    price: fillPrice,
    hasExistingPosition: existingPosition !== null,
  })) {
    throw new PaperTradingError("Position exceeds configured quantity, value, or open-position limits.", 422);
  }
  if (wallet.tradingHalted || wallet.riskHalted) {
    throw new PaperTradingError("Paper trading is halted for this wallet.", 409);
  }
  if (!reserved && !hasBuyingPower(wallet.balance, notional, fees)) {
    throw new PaperTradingError("Insufficient paper wallet balance.", 409);
  }

  const reserveTotal = reserved
    ? roundMoney(order.totalAmount + order.charges)
    : 0;
  const balanceDelta = reserved
    ? roundMoney(reserveTotal - requiredCash)
    : -requiredCash;
  const blockedDelta = reserved
    ? roundMoney(notional - order.totalAmount)
    : notional;
  if (wallet.balance + balanceDelta < 0) {
    throw new PaperTradingError("Insufficient paper wallet balance.", 409);
  }

  const position = existingPosition
    ? await tx.position.update({
        where: { id: existingPosition.id },
        data: {
          quantity: nextQuantity,
          entryPrice: roundMoney(
            ((existingPosition.quantity * existingPosition.entryPrice) + notional) /
              nextQuantity
          ),
          currentPrice: quotePrice,
          margin: roundMoney(existingPosition.margin + notional),
          stopLoss: protections.stopLoss ?? existingPosition.stopLoss,
          target: protections.target ?? existingPosition.target,
        },
      })
    : await tx.position.create({
        data: {
          userId,
          symbol: order.symbol,
          quantity: order.quantity,
          entryPrice: fillPrice,
          currentPrice: quotePrice,
          margin: notional,
          stopLoss: protections.stopLoss,
          target: protections.target,
          orderId: order.id,
        },
      });

  const nextWallet = await tx.wallet.update({
    where: { id: wallet.id },
    data: {
      balance: roundMoney(wallet.balance + balanceDelta),
      blockedMargin: roundMoney(wallet.blockedMargin + blockedDelta),
      realizedPnL: roundMoney(wallet.realizedPnL - fees),
      dayRealizedPnL: roundMoney(wallet.dayRealizedPnL - fees),
    },
  });

  const filledOrder = await tx.order.update({
    where: { id: order.id },
    data: {
      status: "EXECUTED",
      price: fillPrice,
      totalAmount: notional,
      charges: fees,
      slippage: roundMoney(Math.abs(fillPrice - quotePrice) * order.quantity),
      positionId: position.id,
    },
  });
  const trade = await tx.trade.create({
    data: {
      userId,
      orderId: filledOrder.id,
      positionId: position.id,
      side: "BUY",
      symbol: order.symbol,
      quantity: order.quantity,
      price: fillPrice,
      charges: fees,
      entryPrice: position.entryPrice,
      exitPrice: fillPrice,
      totalBuy: notional,
      totalSell: 0,
      profitLoss: -fees,
    },
  });

  if (reserved && reserveTotal > requiredCash) {
    await transaction(
      tx,
      wallet.id,
      reserveTotal - requiredCash,
      "CREDIT",
      `Released unused BUY limit reserve for ${order.symbol}`
    );
  } else if (!reserved) {
    await transaction(
      tx,
      wallet.id,
      requiredCash,
      "DEBIT",
      `PAPER BUY ${order.quantity} ${order.symbol} @ ${fillPrice} (charges ${fees})`
    );
  }

  await updateWalletPnl(tx, userId);
  return { order: filledOrder, position, wallet: nextWallet, trade };
}

async function executeSell(
  tx: Tx,
  userId: string,
  order: { id: string; symbol: string; quantity: number; positionId: string | null },
  quotePrice: number,
  fillPrice: number,
  reserved: boolean
) {
  const wallet = await getWalletForDay(tx, userId);
  const position = order.positionId
    ? await tx.position.findFirst({
        where: { id: order.positionId, userId, status: "OPEN" },
      })
    : await tx.position.findFirst({
        where: { userId, symbol: order.symbol, status: "OPEN" },
      });
  if (!position) {
    throw new PaperTradingError("No matching open position exists.", 404);
  }

  const releasedReservation = reserved ? order.quantity : 0;
  const availableQuantity =
    position.quantity - position.reservedQuantity + releasedReservation;
  if (order.quantity > availableQuantity) {
    throw new PaperTradingError("Sell quantity exceeds the available position.", 409);
  }

  const gross = roundMoney(order.quantity * fillPrice);
  const fees = calculateCharges(gross, "SELL", paperTradingConfig).total;
  const costBasis = roundMoney(order.quantity * position.entryPrice);
  const releasedMargin =
    order.quantity === position.quantity
      ? position.margin
      : roundMoney((position.margin * order.quantity) / position.quantity);
  const remainingQuantity = position.quantity - order.quantity;
  const remainingReserved = Math.max(
    0,
    position.reservedQuantity - releasedReservation
  );
  const updatedPosition = await tx.position.update({
    where: { id: position.id },
    data: {
      quantity: remainingQuantity,
      reservedQuantity: remainingReserved,
      margin: roundMoney(position.margin - releasedMargin),
      currentPrice: quotePrice,
      status: remainingQuantity === 0 ? "CLOSED" : "OPEN",
    },
  });
  const realized = roundMoney(gross - costBasis - fees);
  const cashCredit = roundMoney(releasedMargin + gross - costBasis - fees);
  const nextWallet = await tx.wallet.update({
    where: { id: wallet.id },
    data: {
      balance: roundMoney(wallet.balance + cashCredit),
      blockedMargin: roundMoney(wallet.blockedMargin - releasedMargin),
      realizedPnL: roundMoney(wallet.realizedPnL + realized),
      dayRealizedPnL: roundMoney(wallet.dayRealizedPnL + realized),
    },
  });
  const filledOrder = await tx.order.update({
    where: { id: order.id },
    data: {
      status: "EXECUTED",
      price: fillPrice,
      totalAmount: gross,
      charges: fees,
      slippage: roundMoney(Math.abs(fillPrice - quotePrice) * order.quantity),
      positionId: position.id,
    },
  });
  const trade = await tx.trade.create({
    data: {
      userId,
      orderId: filledOrder.id,
      positionId: position.id,
      side: "SELL",
      symbol: order.symbol,
      quantity: order.quantity,
      price: fillPrice,
      charges: fees,
      entryPrice: position.entryPrice,
      exitPrice: fillPrice,
      totalBuy: costBasis,
      totalSell: gross,
      profitLoss: realized,
    },
  });
  await transaction(
    tx,
    wallet.id,
    cashCredit,
    "CREDIT",
    `PAPER SELL ${order.quantity} ${order.symbol} @ ${fillPrice} (charges ${fees})`
  );
  await updateWalletPnl(tx, userId);
  return { order: filledOrder, position: updatedPosition, wallet: nextWallet, trade };
}

async function releasePendingBuy(
  tx: Tx,
  order: { id: string; userId: string; symbol: string; totalAmount: number; charges: number },
  status: "CANCELLED" | "REJECTED"
) {
  const wallet = await getWalletForDay(tx, order.userId);
  const refund = roundMoney(order.totalAmount + order.charges);
  await tx.wallet.update({
    where: { id: wallet.id },
    data: {
      balance: roundMoney(wallet.balance + refund),
      blockedMargin: roundMoney(wallet.blockedMargin - order.totalAmount),
    },
  });
  await transaction(
    tx,
    wallet.id,
    refund,
    "CREDIT",
    `Released ${status.toLowerCase()} BUY LIMIT reserve for ${order.symbol}`
  );
  await tx.order.update({ where: { id: order.id }, data: { status } });
}

async function releasePendingSell(
  tx: Tx,
  order: { id: string; quantity: number; positionId: string | null },
  status: "CANCELLED" | "REJECTED"
) {
  if (order.positionId) {
    const position = await tx.position.findUnique({
      where: { id: order.positionId },
    });
    if (position) {
      await tx.position.update({
        where: { id: position.id },
        data: {
          reservedQuantity: Math.max(0, position.reservedQuantity - order.quantity),
        },
      });
    }
  }
  await tx.order.update({ where: { id: order.id }, data: { status } });
}

export class PaperTradingRepository {
  async recordSignal(
    userId: string,
    input: {
      strategy: string;
      symbol: string;
      action: "BUY" | "SELL" | "EXIT" | "HOLD";
      reason: string;
      confidence: number;
      executed: boolean;
      paperOrderId?: string | null;
    }
  ) {
    return tradingSignalDb.create({
      data: { ...input, userId },
    });
  }

  async listSignals(userId: string) {
    return tradingSignalDb.findMany({
      where: { userId },
      orderBy: { createdAt: "desc" },
      take: 500,
    });
  }
  async placeOrder(
    userId: string,
    input: PlacePaperOrderInput,
    quotePrice: number
  ) {
    return serializable(async (tx) => {
      const wallet = await getWalletForDay(tx, userId);
      const fillPrice = resolveFillPrice(
        quotePrice,
        input.side,
        input.orderType,
        input.limitPrice ?? null,
        paperTradingConfig.slippagePercent
      );
      const isPending = fillPrice === null;

      if (input.side === "BUY") {
        const reservationPrice = isPending ? input.limitPrice! : fillPrice!;
        await checkBuyRisk(
          tx,
          userId,
          input.symbol,
          input.quantity,
          reservationPrice,
          wallet
        );
        const reservedNotional = roundMoney(input.quantity * reservationPrice);
        const estimatedFees = calculateCharges(
          reservedNotional,
          "BUY",
          paperTradingConfig
        ).total;
        if (!hasBuyingPower(wallet.balance, reservedNotional, estimatedFees)) {
          throw new PaperTradingError("Insufficient paper wallet balance.", 409);
        }

        const order = await tx.order.create({
          data: {
            userId,
            symbol: input.symbol,
            side: "BUY",
            orderType: input.orderType,
            product: "INTRADAY",
            quantity: input.quantity,
            price: fillPrice ?? quotePrice,
            limitPrice: input.limitPrice,
            stopLoss: input.stopLoss,
            target: input.target,
            slippage: 0,
            charges: estimatedFees,
            totalAmount: reservedNotional,
            status: "PENDING",
          },
        });

        if (!isPending) {
          return executeBuy(
            tx,
            userId,
            order,
            quotePrice,
            fillPrice!,
            false,
            { stopLoss: input.stopLoss, target: input.target }
          );
        }

        const reserve = roundMoney(reservedNotional + estimatedFees);
        await tx.wallet.update({
          where: { id: wallet.id },
          data: {
            balance: roundMoney(wallet.balance - reserve),
            blockedMargin: roundMoney(wallet.blockedMargin + reservedNotional),
          },
        });
        await transaction(
          tx,
          wallet.id,
          reserve,
          "DEBIT",
          `Reserved PAPER BUY LIMIT funds for ${input.symbol}`
        );
        return { order, position: null, wallet, trade: null };
      }

      const position = await tx.position.findFirst({
        where: { userId, symbol: input.symbol, status: "OPEN" },
      });
      if (!position) {
        throw new PaperTradingError("No matching open position exists.", 404);
      }
      if (input.quantity > position.quantity - position.reservedQuantity) {
        throw new PaperTradingError("Sell quantity exceeds the available position.", 409);
      }
      const order = await tx.order.create({
        data: {
          userId,
          symbol: input.symbol,
          side: "SELL",
          orderType: input.orderType,
          product: "INTRADAY",
          quantity: input.quantity,
          price: fillPrice ?? quotePrice,
          limitPrice: input.limitPrice,
          slippage: paperTradingConfig.slippagePercent,
          totalAmount: roundMoney(input.quantity * (fillPrice ?? input.limitPrice!)),
          charges: calculateCharges(
            input.quantity * (fillPrice ?? input.limitPrice!),
            "SELL",
            paperTradingConfig
          ).total,
          status: "PENDING",
          positionId: position.id,
        },
      });
      if (!isPending) {
        return executeSell(tx, userId, order, quotePrice, fillPrice!, false);
      }

      await tx.position.update({
        where: { id: position.id },
        data: { reservedQuantity: position.reservedQuantity + input.quantity },
      });
      return { order, position, wallet, trade: null };
    });
  }

  async listOrders(userId: string) {
    return prisma.order.findMany({
      where: { userId },
      orderBy: { createdAt: "desc" },
      take: 200,
    });
  }

  async listAllPendingOrders() {
    return prisma.order.findMany({
      where: { status: "PENDING" },
      orderBy: { createdAt: "asc" },
    });
  }

  async listPositions(userId: string) {
    return prisma.position.findMany({
      where: { userId, status: "OPEN" },
      orderBy: { createdAt: "desc" },
    });
  }

  async listAllOpenPositions() {
    return prisma.position.findMany({
      where: { status: "OPEN" },
      orderBy: { createdAt: "asc" },
    });
  }

  async findOpenPosition(userId: string, positionId: string) {
    return prisma.position.findFirst({
      where: { id: positionId, userId, status: "OPEN" },
    });
  }

  async listTrades(userId: string) {
    return prisma.trade.findMany({
      where: { userId },
      orderBy: { createdAt: "desc" },
      take: 500,
    });
  }

  async getWallet(userId: string) {
    const wallet = await prisma.wallet.findUnique({ where: { userId } });
    if (!wallet) {
      throw new PaperTradingError("Paper wallet not found.", 404);
    }
    return wallet;
  }

  async getTransactions(userId: string) {
    const wallet = await this.getWallet(userId);
    return prisma.transaction.findMany({
      where: { walletId: wallet.id },
      orderBy: { createdAt: "desc" },
      take: 500,
    });
  }

  async getMonitoredSymbols() {
    const [positions, orders] = await Promise.all([
      prisma.position.findMany({
        where: { status: "OPEN" },
        select: { symbol: true },
        distinct: ["symbol"],
      }),
      prisma.order.findMany({
        where: { status: "PENDING" },
        select: { symbol: true },
        distinct: ["symbol"],
      }),
    ]);
    return [...new Set([...positions, ...orders].map(({ symbol }) => symbol))];
  }

  async refreshOpenPositionPrices(symbol: string, price: number) {
    return serializable(async (tx) => {
      const positions = await tx.position.findMany({
        where: { symbol, status: "OPEN" },
        select: { userId: true },
      });
      await tx.position.updateMany({
        where: { symbol, status: "OPEN" },
        data: { currentPrice: price },
      });
      for (const userId of new Set(positions.map((position) => position.userId))) {
        const wallet = await getWalletForDay(tx, userId);
        const allPositions = await tx.position.findMany({
          where: { userId, status: "OPEN" },
          select: { quantity: true, entryPrice: true, currentPrice: true },
        });
        const unrealizedPnL = roundMoney(
          allPositions.reduce(
            (sum, position) =>
              sum +
              calculateUnrealizedPnL(
                position.quantity,
                position.entryPrice,
                position.currentPrice
              ),
            0
          )
        );
        const riskHalted = hasReachedDailyLossLimit(
          wallet.startingCapital,
          paperTradingConfig.maxDailyLossPercent,
          wallet.dayRealizedPnL,
          unrealizedPnL
        );
        await tx.wallet.update({
          where: { id: wallet.id },
          data: {
            unrealizedPnL,
            riskHalted: riskHalted ? true : wallet.riskHalted,
          },
        });
      }
      return positions;
    });
  }

  async closePosition(
    userId: string,
    positionId: string,
    quantity: number,
    quotePrice: number
  ) {
    return serializable(async (tx) => {
      const position = await tx.position.findFirst({
        where: { id: positionId, userId, status: "OPEN" },
      });
      if (!position) {
        throw new PaperTradingError("Open position not found.", 404);
      }

      const available = position.quantity - position.reservedQuantity;
      const closeQuantity = quantity || available;
      if (closeQuantity <= 0 || closeQuantity > available) {
        throw new PaperTradingError("Close quantity exceeds the available position.", 409);
      }
      const fillPrice = applySlippage(
        quotePrice,
        "SELL",
        paperTradingConfig.slippagePercent
      );
      const order = await tx.order.create({
        data: {
          userId,
          symbol: position.symbol,
          side: "SELL",
          orderType: "MARKET",
          product: "INTRADAY",
          quantity: closeQuantity,
          price: quotePrice,
          totalAmount: roundMoney(closeQuantity * quotePrice),
          status: "PENDING",
          positionId: position.id,
        },
      });
      return executeSell(tx, userId, order, quotePrice, fillPrice, false);
    });
  }

  async processPendingOrders(symbol: string, quotePrice: number) {
    const pendingOrders = await prisma.order.findMany({
      where: { symbol, status: "PENDING" },
      orderBy: { createdAt: "asc" },
    });
    for (const pendingOrder of pendingOrders) {
      await serializable(async (tx) => {
        const order = await tx.order.findFirst({
          where: { id: pendingOrder.id, status: "PENDING" },
        });
        if (!order) {
          return;
        }
        if (order.side === "BUY") {
          const wallet = await getWalletForDay(tx, order.userId);
          if (wallet.tradingHalted || wallet.riskHalted) {
            await releasePendingBuy(tx, order, "CANCELLED");
            return;
          }
        }
        const fillPrice = resolveFillPrice(
          quotePrice,
          order.side,
          order.orderType,
          order.limitPrice,
          paperTradingConfig.slippagePercent
        );
        if (fillPrice === null) {
          return;
        }

        if (order.side === "BUY") {
          try {
            await executeBuy(
              tx,
              order.userId,
              order,
              quotePrice,
              fillPrice,
              true,
              { stopLoss: order.stopLoss ?? undefined, target: order.target ?? undefined }
            );
          } catch (error) {
            if (!(error instanceof PaperTradingError)) {
              throw error;
            }
            await releasePendingBuy(tx, order, "REJECTED");
          }
          return;
        }

        if (order.positionId) {
          try {
            await executeSell(tx, order.userId, order, quotePrice, fillPrice, true);
          } catch (error) {
            if (!(error instanceof PaperTradingError)) {
              throw error;
            }
            await releasePendingSell(tx, order, "REJECTED");
          }
        } else {
          await tx.order.update({
            where: { id: order.id },
            data: { status: "REJECTED" },
          });
        }
      });
    }
  }

  async cancelOrder(userId: string, orderId: string) {
    return serializable(async (tx) => {
      const order = await tx.order.findFirst({
        where: { id: orderId, userId, status: "PENDING" },
      });
      if (!order) {
        throw new PaperTradingError("Pending paper order not found.", 404);
      }
      if (order.side === "BUY") {
        await releasePendingBuy(tx, order, "CANCELLED");
      } else if (order.positionId) {
        const position = await tx.position.findUnique({
          where: { id: order.positionId },
        });
        if (position) {
          await tx.position.update({
            where: { id: position.id },
            data: {
              reservedQuantity: Math.max(0, position.reservedQuantity - order.quantity),
            },
          });
        }
      }
      return tx.order.update({
        where: { id: order.id },
        data: { status: "CANCELLED" },
      });
    });
  }

  async setKillSwitch(userId: string, enabled: boolean) {
    return serializable(async (tx) => {
      await getWalletForDay(tx, userId);
      const wallet = await tx.wallet.update({
        where: { userId },
        data: { tradingHalted: enabled },
      });
      if (enabled) {
        const pendingBuys = await tx.order.findMany({
          where: { userId, side: "BUY", status: "PENDING" },
        });
        for (const order of pendingBuys) {
          await releasePendingBuy(tx, order, "CANCELLED");
        }
      }
      return wallet;
    });
  }

  async getPnlHistory(userId: string) {
    const trades = await prisma.trade.findMany({
      where: { userId },
      orderBy: { createdAt: "asc" },
      select: { createdAt: true, profitLoss: true },
    });
    const days = new Map<string, number>();
    for (const trade of trades) {
      const day = istDateKey(trade.createdAt);
      days.set(day, roundMoney((days.get(day) ?? 0) + trade.profitLoss));
    }
    let cumulativePnL = 0;
    return [...days.entries()].map(([date, dailyPnL]) => {
      cumulativePnL = roundMoney(cumulativePnL + dailyPnL);
      return { date, dailyPnL, cumulativePnL };
    });
  }

  async getPortfolioState(userId: string) {
    const [wallet, orders, positions, trades, pnlHistory] = await Promise.all([
      this.getWallet(userId),
      this.listOrders(userId),
      this.listPositions(userId),
      this.listTrades(userId),
      this.getPnlHistory(userId),
    ]);
    return {
      tradingMode: "PAPER",
      wallet,
      orders,
      positions,
      trades,
      pnlHistory,
    };
  }

  async resetWallet(userId: string) {
    return serializable(async (tx) => {
      const wallet = await getWalletForDay(tx, userId);
      await tx.position.updateMany({
        where: { userId },
        data: { orderId: null },
      });
      await tx.order.updateMany({
        where: { userId },
        data: { positionId: null },
      });
      await tx.trade.deleteMany({ where: { userId } });
      await tx.order.deleteMany({ where: { userId } });
      await tx.position.deleteMany({ where: { userId } });
      await tx.transaction.deleteMany({ where: { walletId: wallet.id } });
      return tx.wallet.update({
        where: { id: wallet.id },
        data: {
          balance: wallet.startingCapital,
          blockedMargin: 0,
          realizedPnL: 0,
          unrealizedPnL: 0,
          dayRealizedPnL: 0,
          tradingHalted: false,
          riskHalted: false,
          dayPnlDate: istMidnight(new Date()),
        },
      });
    });
  }

}
