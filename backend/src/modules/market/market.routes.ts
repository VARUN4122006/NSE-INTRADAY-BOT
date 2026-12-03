import { Router } from "express";
import { MarketController } from "./market.controller.js";

const router = Router();
const marketController = new MarketController();

router.get("/quote/:symbol", marketController.getQuote);
router.get("/quotes", marketController.getQuotes);

export default router;
