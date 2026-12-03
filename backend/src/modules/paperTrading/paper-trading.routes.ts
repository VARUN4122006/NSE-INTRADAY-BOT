import { Router } from "express";
import { authenticate } from "../../middleware/auth.middleware.js";
import { PaperTradingController } from "./paper-trading.controller.js";

const router = Router();
const controller = new PaperTradingController();

router.use(authenticate);
router.get("/wallet", controller.getWallet);
router.get("/orders", controller.getOrders);
router.get("/positions", controller.getPositions);
router.get("/trades", controller.getTrades);
router.get("/pnl-history", controller.getPnlHistory);
router.get("/signals", controller.getSignals);
router.get("/events", controller.stream);
router.post("/orders", controller.placeOrder);
router.post("/signals", controller.recordSignal);
router.post("/quotes", controller.upsertQuote);
router.delete("/orders/:orderId", controller.cancelOrder);
router.post("/positions/:positionId/close", controller.closePosition);
router.post("/reset-wallet", controller.resetWallet);
router.post("/kill-switch", controller.setKillSwitch);

export default router;
