import { Router } from "express";
import { AuthController } from "./auth.controller.js";
import { authenticate } from "../../middleware/auth.middleware.js";

const router = Router();

const controller = new AuthController();
router.post("/register", controller.register.bind(controller));
router.post( "/login",controller.login.bind(controller));
router.get("/profile", authenticate, controller.profile.bind(controller));
export default router;