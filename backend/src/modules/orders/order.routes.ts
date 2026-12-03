import { Router } from "express";

import { authenticate } from "../../middleware/auth.middleware.js";

import { OrderController } from "./order.controller.js";

const router = Router();

const controller = new OrderController();

router.post(
  "/buy",
  authenticate,
  controller.buy
);
router.post(
  "/sell",
  authenticate,
  controller.sell
);

export default router;