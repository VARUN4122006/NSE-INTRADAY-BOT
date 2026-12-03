import { Router } from "express";
import { authenticate } from "../../middleware/auth.middleware.js";
import { WalletController } from "./wallet.controller.js";

const router = Router();

const controller = new WalletController();

router.get(
  "/",
  authenticate,
  controller.getWallet
);

router.get(
  "/history",
  authenticate,
  controller.getHistory
);

export default router;