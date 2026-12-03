import { Router } from "express";

import { authenticate } from "../../middleware/auth.middleware.js";

import { PortfolioController } from "./portfolio.controller.js";

const router = Router();

const controller = new PortfolioController();

router.get(
  "/",
  authenticate,
  controller.getPortfolio
);

router.get(
  "/positions",
  authenticate,
  controller.getPositions
);

router.get(
  "/trades",
  authenticate,
  controller.getTrades
);

export default router;