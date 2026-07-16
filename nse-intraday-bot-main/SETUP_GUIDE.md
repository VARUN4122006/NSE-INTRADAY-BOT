# zAck Trading Bot — Manan's Setup Guide
## Paper Trading Ready | Zerodha Kite Connect

---

## 1. Prerequisites

```bash
# Python 3.12 required
python3.12 --version

# Install TA-Lib system dependency first
# Linux:
sudo apt-get install -y libta-lib-dev
# Mac:
brew install ta-lib

# Create virtual environment
python3.12 -m venv venv
source venv/bin/activate        # Linux/Mac
# venv\Scripts\activate         # Windows

# Install all dependencies
pip install -r requirements.txt
```

---

## 2. API Keys You Need

| Key | Where to Get | Cost |
|-----|-------------|------|
| ZERODHA_API_KEY + SECRET | kite.trade/apps → Create New App | ₹500/month |
| ZERODHA_ACCESS_TOKEN | Run token_refresh.py each morning | Free |
| GOOGLE_API_KEY | console.cloud.google.com → Gemini API | Free tier |
| GROQ_API_KEY | console.groq.com (you already have this!) | Free tier |
| NEWS_API_KEY | newsapi.org/register | Free (100 req/day) |
| YOUTUBE_API_KEY | console.cloud.google.com → YouTube Data API v3 | Free (10K/day) |
| EMAIL_APP_PASSWORD | Gmail → Settings → Security → App Passwords | Free |

---

## 3. Configure .env

Fill in all values in the `.env` file:

```
ZERODHA_API_KEY=your_api_key_here
ZERODHA_API_SECRET=your_api_secret_here
ZERODHA_ACCESS_TOKEN=refresh_daily_using_token_refresh.py
GOOGLE_API_KEY=your_gemini_key
GROQ_API_KEY=your_groq_key
NEWS_API_KEY=your_newsapi_key
YOUTUBE_API_KEY=your_youtube_key
EMAIL_APP_PASSWORD=your_16char_gmail_app_password
```

---

## 4. Daily Token Refresh (Every Morning Before 9 AM)

```bash
# Every trading day, run this to get a fresh access token:
python token_refresh.py

# It will:
# 1. Print a login URL
# 2. You open it in browser, login to Zerodha
# 3. Copy the `request_token` from the redirect URL
# 4. Paste it when prompted
# 5. .env is automatically updated with new access token
```

---

## 5. config.yaml — Key Settings (Already Configured for Paper Trading)

These are already set safely in config.yaml:

```yaml
trading_flags:
  paper_trading: true          ✅ NO REAL MONEY — safe to run
  max_trades_per_day: 2        ✅ Conservative start
  risk_per_trade_percent: 1.0  ✅ 1% risk per trade
  underlying_instrument: NIFTY 50
  entry_start_time: "09:30"
  entry_cutoff_time: "13:30"

risk_management:
  max_daily_loss_percent: 2.5  ✅ Auto-halt if losing >2.5%
  max_consecutive_losses: 3    ✅ Stops after 3 losses in a row

risk_tiers:
  - capital <  ₹1L  → 3% risk/trade
  - capital ₹1-3L   → 2% risk/trade  
  - capital >  ₹3L  → 1% risk/trade
```

To go LIVE (only after 2+ weeks paper trading), change ONE line:
```yaml
  paper_trading: false   # ← only change this when ready
```

---

## 6. Run the Bot

```bash
# Terminal 1 — Main trading bot
python trading_bot.py

# Terminal 2 — Live monitoring dashboard  
streamlit run dashboard.py
# Opens at http://localhost:8501
```

---

## 7. Daily Routine

| Time | Action |
|------|--------|
| 8:45 AM | Run `python token_refresh.py` |
| 8:50 AM | Run `python trading_bot.py` |
| 8:50–9:15 AM | Bot fetches global cues, sets direction bias |
| 9:15 AM | You get 20 seconds to override direction (CE/PE) or press Enter |
| 9:30–13:30 | Bot auto-trades (paper mode) |
| 3:15 PM | Bot auto squares off all positions |
| EOD | Email report sent to your Gmail |

---

## 8. What to Track (First 2 Weeks)

Monitor these metrics in the Streamlit dashboard:
- **Win Rate**: Target >55%
- **Avg Risk:Reward**: Target >1.5:1  
- **Max Daily Drawdown**: Should stay under 2.5%
- **Best Strategy**: Which of the 5 whitelisted strategies wins most

---

## 9. Whitelisted Strategies (Active by Default)

1. `EMA_Cross_RSI` — EMA crossover confirmed by RSI
2. `Momentum_VWAP_RSI` — VWAP + RSI momentum (default strategy)
3. `VWAP_Reversion` — Mean reversion to VWAP on range days
4. `Breakout_Prev_Day_HL` — Previous day high/low breakout
5. `Expiry_Momentum_Scalp` — Expiry day gamma scalp (reduced size)

---

## 10. Folder Structure

```
zAck_trading_bot/
├── trading_bot.py          ← Main bot (run this)
├── dashboard.py            ← Streamlit dashboard
├── agents.py               ← Multi-agent trading logic
├── strategy_factory.py     ← All strategy definitions
├── regime.py               ← Market regime detector
├── infra.py                ← Core infrastructure (state, retry, costs)
├── sentiment_agent.py      ← News + LLM sentiment
├── langgraph_agent.py      ← LangGraph orchestration
├── rag_service.py          ← RAG-based strategy selection
├── option_chain.py         ← Options chain analysis
├── pcr_feed.py             ← Put-Call Ratio feed
├── indicator_calculator.py ← Technical indicators
├── indicators.py           ← Indicator helpers
├── market_trend.py         ← Pre-market global cues
├── market_context.py       ← Composite market context
├── backtester.py           ← Built-in backtester
├── loss_analyzer.py        ← Post-trade loss analysis
├── reporting.py            ← P&L reports + email
├── fii.py                  ← FII/DII institutional data
├── youtube_sentiment.py    ← YouTube sentiment analysis
├── config.yaml             ← Your configuration (edit this)
├── .env                    ← Your API keys (NEVER commit this)
├── token_refresh.py        ← Daily Zerodha token helper
├── state/                  ← Auto-created: P&L, trade history
└── cache/                  ← Auto-created: instrument cache
```

---

## Support

- Zerodha KiteConnect Docs: https://kite.trade/docs/connect/v3/
- KiteConnect Python SDK: https://github.com/zerodha/pykiteconnect
- Original Repo: https://github.com/zackakshayy/zAck_trading_bot
