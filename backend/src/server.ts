import "dotenv/config";

import app from "./app.js";
import { env } from "./config/env.js";
import { startPaperTradingScheduler } from "./modules/paperTrading/paper-trading.scheduler.js";

const PORT = env.PORT;
let stopPaperTradingScheduler: (() => void) | undefined;

const server = app.listen(PORT, () => {
    stopPaperTradingScheduler = startPaperTradingScheduler();
    console.log(`
======================================
 TradeSim AI Backend Started
======================================

 Server : http://localhost:${PORT}

 Mode   : ${process.env.NODE_ENV}

======================================
`);
});

server.on("close", () => {
    stopPaperTradingScheduler?.();
});