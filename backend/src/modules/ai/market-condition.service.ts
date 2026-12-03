interface MarketConditionsResponse {
  date: string;
  conditions: string[];
}

export class MarketConditionService {
  private mlServiceUrl: string;
  private cache: Map<string, { data: any; expiresAt: number }>;
  private cacheDurationMs = 5 * 60 * 1000; // 5 minutes cache

  constructor() {
    this.mlServiceUrl = process.env.ML_SERVICE_URL || "http://localhost:8000";
    this.cache = new Map();
  }

  async getConditionsForDate(dateStr?: string): Promise<string[]> {
    const targetDate = dateStr || new Date().toISOString().split("T")[0];

    // Check cache
    const cached = this.cache.get(targetDate);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.data;
    }

    try {
      const response = await fetch(`${this.mlServiceUrl}/api/conditions?date=${targetDate}`);
      if (!response.ok) {
        throw new Error(`ML service responded with status ${response.status}`);
      }

      const data = (await response.json()) as MarketConditionsResponse;
      
      // Save in cache
      this.cache.set(targetDate, {
        data: data.conditions,
        expiresAt: Date.now() + this.cacheDurationMs,
      });

      return data.conditions;
    } catch (error) {
      console.error(`Failed to fetch market conditions for ${targetDate} from ML Service:`, error);
      return ["UNKNOWN"];
    }
  }

  async getEconomicCalendar() {
    try {
      const response = await fetch(`${this.mlServiceUrl}/api/calendar`);
      if (!response.ok) {
        throw new Error(`ML service responded with status ${response.status}`);
      }
      return await response.json();
    } catch (error) {
      console.error("Failed to fetch economic calendar from ML Service:", error);
      return { events: {} };
    }
  }

  async getMarketTrend() {
    const cacheKey = "market_trend";
    const cached = this.cache.get(cacheKey);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.data;
    }

    try {
      const response = await fetch(`${this.mlServiceUrl}/api/trend`);
      if (!response.ok) {
        throw new Error(`ML service responded with status ${response.status}`);
      }

      const data = await response.json();

      this.cache.set(cacheKey, {
        data,
        expiresAt: Date.now() + this.cacheDurationMs,
      });

      return data;
    } catch (error) {
      console.error("Failed to fetch market trend from ML Service:", error);
      return {
        verdict: "NEUTRAL",
        sentiment: "Neutral",
        composite: 0.0,
        components: {},
        summary: "Failed to fetch market trend. Fallback to NEUTRAL."
      };
    }
  }
}
