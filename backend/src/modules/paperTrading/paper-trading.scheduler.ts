import { paperTradingConfig } from "./paper-trading.config.js";
import { PaperTradingService } from "./paper-trading.service.js";

export function startPaperTradingScheduler() {
  const service = new PaperTradingService();
  let stopped = false;
  let timer: NodeJS.Timeout | undefined;

  const tick = async () => {
    try {
      await service.runMarketTick();
    } catch (error) {
      console.error("Paper trading scheduler tick failed.", {
        errorType: error instanceof Error ? error.name : "UnknownError",
      });
    } finally {
      if (!stopped) {
        timer = setTimeout(tick, paperTradingConfig.schedulerIntervalMs);
      }
    }
  };

  void tick();
  return () => {
    stopped = true;
    if (timer) {
      clearTimeout(timer);
    }
  };
}
