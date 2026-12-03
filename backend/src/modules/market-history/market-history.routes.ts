import { Router } from "express";
import { MarketHistoryController } from "./market-history.controller.js";

const router = Router();
const marketHistoryController = new MarketHistoryController();

router.get("/:symbol", marketHistoryController.getHistory);
router.post("/:symbol", marketHistoryController.createCandle);

export default router;
