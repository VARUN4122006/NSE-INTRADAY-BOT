# zAck Trading Bot — Complete Strategy Document
### Manan Panchal | CHARUSAT AIML | June 2026

---

## Executive Summary

This document defines the complete trading strategy for the zAck Groww trading bot, adapted for NSE options (NIFTY 50) paper trading and eventual live deployment. The strategy is a **multi-layer, agent-driven, options-buying system** built on three pillars: regime-aware signal generation, ML-enhanced decision making, and hard risk management gates. The system never writes/sells options — it only buys long calls or long puts, capping maximum loss to the premium paid.

---

## 1. Strategy Philosophy

**Core thesis:** Indian markets (NIFTY 50) exhibit predictable intraday directional regimes driven by global cues, institutional flow, and technical momentum. By combining quantitative regime detection, LLM-based sentiment synthesis, and strict transaction-cost-aware position sizing, the bot can generate positive expected value trades while keeping drawdowns bounded.

**Three non-negotiables:**
1. Never risk more than the defined % of capital on any single trade
2. Every trade decision is evaluated in **net terms** (after all configured fee components)
3. No new entries after 13:30 — theta and bid-ask spreads widen in the final 75 minutes

---

## 2. Universe & Instrument

| Parameter | Value |
|-----------|-------|
| Underlying | NIFTY 50 (^NSEI) |
| Instrument type | NSE Options (NFO) — LONG only |
| Direction | BUY CE (bullish signal) or BUY PE (bearish signal) |
| Strike selection | Delta-targeted: 0.40–0.55 (near-ATM) |
| DTE range | Minimum 2 days to expiry |
| Lot size | NIFTY = 25 units/lot |
| Product type | MIS (intraday, auto-squared at 3:15 PM) |
| Exchange | NSE / NFO |

**Why options buying only?** Risk is capped at the premium paid. No margin calls, no unlimited downside. A NIFTY CE/PE at ATM costs roughly ₹150–400 premium — that is the maximum loss per lot, making position sizing exact and predictable.

---

## 3. Daily Routine & Timeline

| Time (IST) | Action |
|------------|--------|
| 08:45 AM | Run `token_refresh.py` — generate fresh Groww access token |
| 08:50 AM | Bot starts, pre-market module activates |
| 08:50–09:15 AM | Global cues fetched: US futures (ES=F, NQ=F), Asia (Nikkei, Hang Seng), GIFT Nifty, prior-day price action |
| 09:15 AM | Directional bias locked (CE = bullish / PE = bearish). 20-second operator override window |
| 09:15–09:30 AM | Sentiment agent runs: NewsAPI headlines + YouTube financial channels + LLM synthesis |
| 09:30 AM | **Entry window opens** — strategy loop begins (15-minute reassessment cycle) |
| 09:30–10:15 AM | Prime window — full position size allowed |
| 10:15–11:30 AM | Normal window — full position size |
| 11:30–12:30 PM | Extended prime window — full position size |
| 12:30–13:30 PM | Lunch drift — 50% position size (time-of-day sizing active) |
| **13:30 PM** | **Hard entry cutoff — NO new entries after this** |
| 14:00 PM | Any open positions force-closed (hard exit) |
| 15:15 PM | MIS auto-square-off deadline |
| EOD | Email P&L report sent |

---

## 4. Signal Generation Pipeline

Every potential trade passes through **6 sequential layers**. All layers must pass (or be inconclusive/bypassed) before an order is placed.

### Layer 1: Global Context & Directional Bias

The `market_trend.py` module synthesizes overnight global cues into a directional score (-1.0 to +1.0):

| Source | Weight | Rationale |
|--------|--------|-----------|
| GIFT Nifty futures | 30% | Most direct NIFTY proxy |
| NIFTY open gap | 25% | Immediate price action signal |
| US Futures (ES/NQ/YM) | 18% | Dominant overnight driver |
| US Cash Indices | 10% | Prior-close confirmation |
| Asia (Nikkei/Hang Seng) | 10% | Regional sentiment |
| Prior price action | 7% | Trend continuation bias |

Score > +0.50 → **Strong Bullish** (CE bias) | Score < -0.50 → **Strong Bearish** (PE bias) | |Score| < 0.15 → **Neutral** (no trade)

### Layer 2: Sentiment Synthesis (LLM Agent)

`sentiment_agent.py` + `youtube_sentiment.py` run in parallel:

- **NewsAPI**: financial headlines, filtered and scored
- **YouTube**: transcripts from `@AkshatZayn`, `@LearningMarketsWithManish` (weight 2x vs news)
- **LLM synthesis**: Gemini/Groq produces a structured verdict with direction + confidence
- **Output**: BULLISH / BEARISH / NEUTRAL with 0–1 confidence score

Sentiment is captured once at 09:15 AM and refreshed only if:
- NIFTY moves ±1.0% from the morning baseline, OR
- VIX changes ±25% from baseline, OR
- Automated sentiment regime flips direction

### Layer 3: Regime Detection

`regime.py` classifies the day into one of 5 regimes:

| Regime | Condition | Strategy Family |
|--------|-----------|-----------------|
| TRENDING | ADX > 25, clear directional bias | Momentum strategies — full size |
| RANGING | ADX < 20, low open range | VWAP Reversion — 50% size |
| PRE_EVENT | Known event within 3 days | Sit out (straddles excluded — buy-only) |
| POST_EVENT | Event occurred, wait until 10:30 AM | No entries before 10:30 |
| EXPIRY | DTE ≤ 1 | Gamma scalp — 50% size, exit by 14:30 |
| UNCLEAR | No clean regime | Sit out (require_clean_regime: true) |

VIX gates apply on top:
- VIX < 12 → No trade (market too calm, theta exceeds expected move)
- VIX > 25 → No trade (too volatile, option premiums unpredictably expensive)
- VIX > 18 → MODERATE mode forced (no aggressive sizing)

### Layer 4: Strategy Selection (5-Layer Cascade)

`strategy_factory.py` selects the active strategy via a deterministic cascade (no LLM required for selection):

1. **Hard pins**: expiry day → `Expiry_Momentum_Scalp`; event day → sit out
2. **Gap override**: |open gap| > 0.8% → `Breakout_Prev_Day_HL`
3. **Indicator overrides**: BB squeeze / NR7 / RSI extreme / volume spike / Supertrend flip
4. **Regime table**: VIX × IV × Sentiment matrix maps to whitelisted strategy
5. **Default fallback**: `Momentum_VWAP_RSI`

**Whitelisted strategies** (only these 5 may trade):

| Strategy | Regime | Signal Logic |
|----------|--------|--------------|
| `EMA_Cross_RSI` | TRENDING | EMA 20/50 crossover + RSI confirmation |
| `Momentum_VWAP_RSI` | TRENDING | Price vs VWAP + RSI momentum (default) |
| `VWAP_Reversion` | RANGING | Price deviation from VWAP — mean reversion |
| `Breakout_Prev_Day_HL` | TRENDING | Previous day high/low breakout with volume |
| `Expiry_Momentum_Scalp` | EXPIRY | Gamma acceleration near ATM on expiry |

### Layer 5: Setup Scoring (Weighted Confluence)

Every signal is scored 0–100 across 7 factors. A trade requires **score ≥ 65** to enter:

| Factor | Weight | What it Checks |
|--------|--------|----------------|
| Direction alignment | 20 | Signal agrees with day sentiment + global bias |
| 15-minute confirmation | 25 | 15m RSI > 50 AND price > 15m EMA20 (for CE) |
| Put-Call Ratio | 15 | PCR > 1.2 confirms bullish; PCR < 0.8 confirms bearish |
| OI Wall | 15 | No heavy call-wall resistance (for CE entries) |
| ATR Momentum | 15 | Avg ATR per bar > threshold (market moving, not grinding) |
| Day Quality | 10 | ADX confirms trending/range day as expected |
| RSI Exhaustion | 18 | No RSI divergence indicating reversal at entry point |

- Score ≥ 85 → **Full position size**
- Score 65–84 → **75% position size**
- Score < 65 → **No trade**

### Layer 6: Options Chain Gate

`option_chain.py` validates the specific strike before execution:

- **Liquidity**: Bid-ask spread ≤ 2% of premium AND OI ≥ 50,000 contracts
- **IV Rank**: Skip if IV Rank > 60 (buying expensive premium)
- **IV vs Realized Vol**: Skip if IV > 2.5x realized 20-day vol
- **Delta targeting**: Select strike where delta is 0.40–0.55 (near ATM)
- **DTE sizing**: Position size scaled by DTE (5+ DTE = 100%, 0 DTE = 50%)

---

## 5. Position Sizing

### Base Formula

```
Capital at Risk = Account Capital × risk_per_trade_percent (1.0%)
Lots = floor(Capital at Risk / (Stop Loss Points × Lot Size))
```

Example: ₹1,00,000 capital, 1% risk, 25-point SL, 25 units/lot:
- Capital at Risk = ₹1,000
- Lots = floor(1000 / (25 × 25)) = floor(1000/625) = 1 lot

### Tiered Risk by Capital

| Account Size | Risk Per Trade | Rationale |
|-------------|---------------|-----------|
| < ₹1,00,000 | 3% | Higher % needed for minimum viable lot |
| ₹1,00,000 – ₹3,00,000 | 2% | Balanced growth/protection phase |
| > ₹3,00,000 | 1% | Capital preservation priority |

### Mode Switching (Automatic)

| Mode | Trigger | Risk % | Max Trades/Day | Trail % |
|------|---------|--------|----------------|---------|
| MODERATE (default) | Always start here | 1.0% | 2 | 15% |
| AGGRESSIVE | 3+ wins in last 5 trades, drawdown < 5% | 2.0% | 5 | 20% |
| MODERATE (forced) | 2 consecutive losses OR VIX > 18 OR drawdown > 8% | 1.0% | 2 | 15% |

### Time-of-Day Sizing

| Window | Size Factor |
|--------|------------|
| 09:30–10:15 AM | 100% (prime) |
| 10:15–11:30 AM | 100% |
| 11:30–12:30 PM | 100% (prime) |
| 12:30–13:30 PM | 50% (lunch drift) |
| After 13:30 PM | 0% (blocked) |

---

## 6. Transaction Cost Model

Every trade is evaluated in **net terms** using configured transaction-cost rates. Verify those rates against Groww's current contract note. A gross profit that doesn't clear costs is rejected.

| Fee Component | Rate | Applied On |
|--------------|------|-----------|
| Brokerage | ₹20 flat | Per executed order |
| STT | 0.10% | Sell-side premium only |
| Exchange Transaction | 0.035% | Both sides (premium turnover) |
| SEBI charge | 0.0001% | Both sides |
| Stamp duty | 0.003% | Buy side only |
| GST | 18% | On brokerage + exchange + SEBI |

**Minimum net profit required to enter or book: ₹150**. If the target profit after all costs is less than ₹150, the trade is skipped.

---

## 7. Exit Strategy

### Profit Exits (Partial 40/40/20 Framework)

| Exit | Trigger | Action |
|------|---------|--------|
| T1 (partial) | Premium gains +30% | Sell 40% of position; SL moved to breakeven |
| T2 (partial) | Premium gains +60% | Sell 40% of position; trail remaining 20% |
| Runner (20%) | Held with tight trail | Trail at 5% after T2; widened on HIGH conviction days |
| Hard time exit | 14:00 PM | Force-close all positions |
| High conviction hold | Score ≥ 65 + TRENDING + in profit | Hold runner until 15:15 PM |

### Stop Loss Exits

- **Hard SL**: 25% of entry premium (e.g., bought at ₹200 → exit at ₹150)
- **Trailing SL**: 15% trail from highest premium reached (MODERATE mode)
- **Indicator exit (PSAR)**: Parabolic SAR flip — only exits if in profit (profit-protector mode)
- **Reversal exit**: RSI divergence confirmed by VWAP/EMA-9 breach — exits even at a loss

### Circuit Breakers (Hard Stops — No Override)

| Breaker | Threshold | Action |
|---------|-----------|--------|
| Daily loss limit | -2.5% of capital | Halt all new entries for the day |
| Consecutive losses | 3 in a row | Halt session; restart resets counter |
| Weekly loss limit | -5% of capital | Halt new entries for remainder of week |
| Drawdown → MODERATE | >8% equity drawdown | Force MODERATE mode |
| Max trades/day | 2 (MODERATE) / 5 (AGGRESSIVE) | No new entries once hit |
| Expiry day risk | 50% size, max 1 trade, exit by 14:30 | Auto-applied on expiry days |

---

## 8. ML Enhancement Layer (Phase 2 — Week 2+)

The base bot uses rule-based regime detection and LLM sentiment. The ML layer adds a quantitative prediction signal on top.

### Integration Points

| Module | Current (zAck) | ML Enhancement |
|--------|---------------|----------------|
| `regime.py` | ADX + VIX rules | + GRU classifier (40% weight) for regime label |
| `agents.py` | Rule-based signal gates | + XGBoost ensemble direction classifier |
| `strategy_factory.py` | Deterministic cascade | + Confidence-weighted strategy scoring |
| `sentiment_agent.py` | textblob + Gemini | Replace textblob with Groq LLM (already available) |

### Proposed ML Models

**1. GRU + Attention (Primary Signal)**
- Input: 60-bar OHLCV + 12 technical features (VWAP, ATR, RSI, BB, OBV)
- Output: directional probability (CE / PE / HOLD) + confidence 0–1
- Training: NSE NIFTY 5-minute data, 2-year rolling window, walk-forward validation
- Retrain: monthly

**2. XGBoost Ensemble (Direction Classifier)**
- Input: 20+ engineered features (momentum, volatility, volume, options data)
- Output: binary direction + probability calibration (Platt scaling)
- Target: >58% accuracy on out-of-sample NSE data

**3. Regime Classifier (from Conference Paper)**
- Neural ODE or LSTM adapted from clinical time-series work
- Input: irregular tick data (handles non-uniform sampling naturally)
- Output: TRENDING / RANGING / VOLATILE with transition probabilities
- Plug-in point: `regime.py` → `MLRegimeClassifier.predict(df)` alongside existing rules

### Ensemble Vote Logic

```python
# Trade only if ≥ 2 of 3 signals agree AND rule-based gates pass
gru_signal     = gru_model.predict(features)      # CE / PE / HOLD
xgb_signal     = xgb_model.predict(features)      # CE / PE / HOLD
regime_signal  = neural_ode.classify(tick_data)   # TRENDING/RANGING/VOLATILE

votes = [gru_signal, xgb_signal, rule_based_signal]
if votes.count(majority) >= 2 and risk_gate_passes():
    place_order(majority_direction)
```

---

## 9. Backtesting & Validation Protocol

Before going live, the following validation criteria must be met from paper trading data:

| Metric | Minimum Threshold | Target |
|--------|------------------|--------|
| Win rate | > 52% | > 58% |
| Average R:R | > 1.3:1 | > 1.8:1 |
| Sharpe Ratio | > 1.0 | > 1.5 |
| Max daily drawdown | < 3% | < 2% |
| Max trade drawdown | < 35% of premium | < 25% |
| Profit factor | > 1.2 | > 1.5 |
| Consecutive loss streak | < 5 | < 3 |
| Paper trading duration | 2 weeks minimum | 4 weeks |

**Walk-forward validation** (not simple train/test split) is mandatory for ML models. Each month's model is trained on all prior data, tested on the next unseen month, with no look-ahead bias.

---

## 10. Risk Management Summary

```
Account Capital
     │
     ├── Max Daily Loss Limit (2.5%) ──────────────── HARD STOP
     │
     ├── Per-Trade Risk (1–3% tiered) ─────────────── SIZE CONTROL
     │         │
     │         ├── Setup Score Gate (≥65) ──────────── ENTRY FILTER
     │         ├── Transaction Cost Gate (≥₹150 net) ── ENTRY FILTER
     │         ├── IV Rank Gate (≤60) ──────────────── ENTRY FILTER
     │         └── Time Gate (09:30–13:30 only) ──────── ENTRY FILTER
     │
     └── Per-Position Exits
               ├── Hard SL: -25% of premium ─────────── MANDATORY
               ├── Trailing SL: 15% trail ──────────────── DYNAMIC
               ├── PSAR indicator exit (profit only) ──── SMART EXIT
               ├── T1 partial exit: +30% ───────────────── PROFIT LOCK
               ├── T2 partial exit: +60% ───────────────── PROFIT LOCK
               └── Hard time exit: 14:00 PM ─────────── MANDATORY
```

---

## 11. Phase Rollout Plan

### Phase 1 — Paper Trading (Weeks 1–2)
- Run `paper_trading: true` — zero real capital at risk
- Log all signals, hold reasons, and strategy performance
- Target: establish baseline win rate and R:R per strategy
- **Go/No-Go**: win rate >52% AND max drawdown <3% for 10+ trading days

### Phase 2 — ML Integration (Weeks 2–3, parallel)
- Inject GRU + XGBoost models into `regime.py` and `agents.py`
- Replace `textblob` sentiment with Groq-based LLM calls
- Run ML-enhanced signals in shadow mode alongside rule-based signals
- Compare signal quality: ML-enhanced vs pure rule-based

### Phase 3 — Live Trading (Small Capital, Week 4+)
- Switch `paper_trading: false`
- Start with 1 lot maximum, ₹50,000 capital allocation
- Risk tiers apply automatically (3% risk on <₹1L → ₹1,500 max risk/trade)
- Monitor for 2 weeks; scale up only if live results match paper results

### Phase 4 — Scale-Up (Month 2+)
- Increase capital allocation based on Sharpe ratio and drawdown performance
- Add BANKNIFTY as second underlying (separate config entry)
- Consider debit spreads (`debit_spread: enable: true`) for lower-cost exposure
- Monthly model retraining with new NSE data

---

## 12. Key Files Reference

| File | Role |
|------|------|
| `trading_bot.py` | Main orchestrator — run this daily |
| `config.yaml` | All strategy parameters — single source of truth |
| `strategy_factory.py` | All 5 whitelisted strategy implementations |
| `regime.py` | Market regime classifier (ML plug-in point) |
| `agents.py` | Multi-agent signal coordination (ML plug-in point) |
| `infra.py` | Transaction costs, risk tiers, NSE calendar, state I/O |
| `sentiment_agent.py` | LLM sentiment synthesis (swap textblob → Groq here) |
| `option_chain.py` | Delta targeting, IV rank, liquidity gate |
| `backtester.py` | Walk-forward validation |
| `dashboard.py` | Live Streamlit P&L monitor |
| `token_refresh.py` | Groww access-token refresh helper |

---

*Document prepared for paper trading Phase 1 deployment — June 2026*
*Underlying repo: github.com/zackakshayy/zAck_trading_bot*
