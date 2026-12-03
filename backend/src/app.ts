import express from "express";
import cors from "cors";
import helmet from "helmet";
import morgan from "morgan";
import { env } from "./config/env.js";
import { errorHandler } from "./middleware/error.middleware.js";
import authRoutes from "./modules/auth/auth.routes.js";
import walletRoutes from "./modules/wallet/wallet.routes.js";
import orderRoutes from "./modules/orders/order.routes.js";
import portfolioRoutes from "./modules/portfolio/portfolio.routes.js";
import marketRoutes from "./modules/market/market.routes.js";
import marketHistoryRoutes from "./modules/market-history/market-history.routes.js";
import aiRoutes from "./modules/ai/ai.routes.js";
import paperTradingRoutes from "./modules/paperTrading/paper-trading.routes.js";

const app = express();

app.use(helmet());

app.use(cors({
    origin: env.FRONTEND_URL,
    credentials: true
}));

app.use(express.json());

app.use(express.urlencoded({
    extended: true
}));

app.use(morgan("dev"));
app.use("/api/auth", authRoutes);
app.use("/api/wallet", walletRoutes);
app.use("/api/orders", orderRoutes);
app.use("/api/portfolio", portfolioRoutes);
app.use("/api/market", marketRoutes);
app.use("/api/market/history", marketHistoryRoutes);
app.use("/api/ai", aiRoutes);
app.use("/api/paper-trading", paperTradingRoutes);

app.use(errorHandler);

app.get("/", (req, res) => {
    res.json({
        success: true,
        message: "Welcome to TradeSim AI Backend"
    });
});

export default app;