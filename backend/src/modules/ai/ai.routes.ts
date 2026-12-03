import { Router } from "express";
import { AIController } from "./ai.controller.js";

const router = Router();
const aiController = new AIController();

router.get("/conditions", aiController.getMarketConditions.bind(aiController));
router.get("/calendar", aiController.getEconomicCalendar.bind(aiController));
router.get("/trend", aiController.getMarketTrend.bind(aiController));

export default router;
