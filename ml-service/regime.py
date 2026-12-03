"""
Market-regime classifier (playbook Part 3 — "the mandatory first step every day").

Maps the morning's context into ONE of five regimes and the buy-only strategy
family that fits it — or stands the bot down when there is no clean regime:

  1. TRENDING     → directional ATM momentum buys
  2. RANGE        → wait-for-breakout only (no naked buys inside a range)
  3. PRE_EVENT    → sit out (buy-only can't run the doc's straddle/spread)
  4. POST_EVENT   → wait-and-trade the confirmed direction after the open chaos
  5. EXPIRY       → expiry gamma scalp
  UNCLEAR         → no clean regime → no trade

Pure logic (no I/O): the orchestrator gathers the inputs (day-quality from its
existing TA, VIX, expiry, event calendar, direction) and this returns a
RegimeResult. Strategy families reuse the bot's existing strategy names so the
deterministic selector simply picks within the regime-appropriate set.
"""
from __future__ import annotations

import logging
import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import Optional, Tuple

class GRUClassifier:
    def __init__(self, input_dim: int = 17, hidden_dim: int = 16, num_classes: int = 3, seed: int = 42):
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.num_classes = num_classes
        
        # Deterministically initialize weights so that it's robust and consistent
        rng = np.random.default_rng(seed)
        
        # GRU weights
        self.W_z = rng.normal(0.0, 0.1, (hidden_dim, input_dim))
        self.W_r = rng.normal(0.0, 0.1, (hidden_dim, input_dim))
        self.W_h = rng.normal(0.0, 0.1, (hidden_dim, input_dim))
        
        self.U_z = rng.normal(0.0, 0.1, (hidden_dim, hidden_dim))
        self.U_r = rng.normal(0.0, 0.1, (hidden_dim, hidden_dim))
        self.U_h = rng.normal(0.0, 0.1, (hidden_dim, hidden_dim))
        
        self.b_z = rng.normal(0.0, 0.01, (hidden_dim,))
        self.b_r = rng.normal(0.0, 0.01, (hidden_dim,))
        self.b_h = rng.normal(0.0, 0.01, (hidden_dim,))
        
        # Output layer
        self.W_y = rng.normal(0.0, 0.1, (num_classes, hidden_dim))
        self.b_y = rng.normal(0.0, 0.01, (num_classes,))
        
    def sigmoid(self, x):
        return 1.0 / (1.0 + np.exp(-np.clip(x, -50, 50)))
        
    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """
        X shape: (seq_len, input_dim)
        Returns: (num_classes,) probabilities
        """
        h = np.zeros(self.hidden_dim)
        for t in range(X.shape[0]):
            x_t = X[t]
            z_t = self.sigmoid(np.dot(self.W_z, x_t) + np.dot(self.U_z, h) + self.b_z)
            r_t = self.sigmoid(np.dot(self.W_r, x_t) + np.dot(self.U_r, h) + self.b_r)
            h_tilde = np.tanh(np.dot(self.W_h, x_t) + np.dot(self.U_h, r_t * h) + self.b_h)
            h = (1.0 - z_t) * h + z_t * h_tilde
            
        logits = np.dot(self.W_y, h) + self.b_y
        exp_logits = np.exp(logits - np.max(logits))
        return exp_logits / np.sum(exp_logits)

def extract_gru_features(df: pd.DataFrame, seq_len: int = 15) -> np.ndarray:
    """
    Extracts 17 features from df:
    OHLCV (5 features) + 12 technical features (rsi, ema_9, ema_15, ema_20, ema_21, ema_50, macd, macd_signal, atr, vwap, bb_bandwidth, adx).
    Returns a numpy array of shape (seq_len, 17) normalized and filled with 0.0 where missing.
    """
    feature_cols = [
        "open", "high", "low", "close", "volume",
        "rsi", "ema_9", "ema_15", "ema_20", "ema_21", "ema_50",
        "macd", "macd_signal", "atr", "vwap", "bb_bandwidth", "adx"
    ]
    
    # Verify/fill missing columns
    temp_df = pd.DataFrame(index=df.index)
    for col in feature_cols:
        if col in df.columns:
            temp_df[col] = df[col]
        else:
            temp_df[col] = 0.0
            
    # Forward fill and then backfill / fillna with 0.0
    temp_df = temp_df.ffill().bfill().fillna(0.0)
    
    # Get last seq_len rows
    data = temp_df[feature_cols].tail(seq_len).values
    
    # Pad with zeros if less than seq_len
    if len(data) < seq_len:
        padding = np.zeros((seq_len - len(data), 17))
        data = np.vstack([padding, data])
        
    # Normalize features relative to sequence reference
    norm = np.copy(data)
    ref_price = data[0, 3] # close of first bar in sequence
    if ref_price > 0:
        price_cols = [0, 1, 2, 3, 6, 7, 8, 9, 10, 14]
        for col in price_cols:
            norm[:, col] = (norm[:, col] / ref_price) - 1.0
            
    mean_vol = np.mean(norm[:, 4])
    if mean_vol > 0:
        norm[:, 4] = norm[:, 4] / mean_vol
        
    norm[:, 5] = norm[:, 5] / 100.0
    
    if ref_price > 0:
        norm[:, 11] = norm[:, 11] / ref_price
        norm[:, 12] = norm[:, 12] / ref_price
        norm[:, 13] = norm[:, 13] / ref_price
        
    norm[:, 15] = norm[:, 15] / 100.0
    norm[:, 16] = norm[:, 16] / 100.0
    
    return norm


# Canonical strategy universe (must match strategy_factory / langgraph_agent).
ALL_STRATEGIES = (
    "Gemini_Default", "Supertrend_MACD", "Volatility_Cluster_Reversal",
    "Volume_Spread_Analysis", "EMA_Cross_RSI", "Momentum_VWAP_RSI",
    "Breakout_Prev_Day_HL", "Opening_Range_Breakout", "BB_Squeeze_Breakout",
    "MA_Crossover", "RSI_Divergence", "Reversal_Detector",
    "VWAP_Reversion", "NR7_Compression", "Expiry_Momentum_Scalp",
)

# Regime-appropriate, BUY-ONLY strategy families.
# Trend-following set for normal/high vol (VIX ≥ low_vix_threshold).
_DIRECTIONAL = ("EMA_Cross_RSI", "Supertrend_MACD", "Momentum_VWAP_RSI",
                "Breakout_Prev_Day_HL", "Gemini_Default")
# Low-vol "grind" trending: VWAP-anchored momentum / mean-reversion fire more
# readily than CPR breakouts when the market isn't moving much. This keeps the
# cascade's natural VIX_LOW pick (VWAP_Reversion) INSIDE the regime family
# instead of falling through to the last-resort Gemini_Default.
_DIRECTIONAL_LOWVOL = ("Momentum_VWAP_RSI", "VWAP_Reversion", "EMA_Cross_RSI",
                       "Gemini_Default")
_POST_EVENT  = ("EMA_Cross_RSI", "Supertrend_MACD", "Momentum_VWAP_RSI",
                "Breakout_Prev_Day_HL")
_BREAKOUT    = ("Breakout_Prev_Day_HL", "Opening_Range_Breakout",
                "NR7_Compression", "BB_Squeeze_Breakout")
_EXPIRY      = ("Expiry_Momentum_Scalp",)


@dataclass
class RegimeResult:
    regime: str                       # TRENDING | RANGE | PRE_EVENT | POST_EVENT | EXPIRY | UNCLEAR
    direction: str = "NEUTRAL"        # BULLISH | BEARISH | NEUTRAL
    clean: bool = True                # False only for UNCLEAR
    sit_out: bool = False             # True → stand down for the day
    reason: str = ""
    allowed_strategies: Tuple[str, ...] = field(default_factory=tuple)
    entry_not_before: Optional[str] = None   # "HH:MM" (post-event wait gate)

    def excluded(self) -> set:
        """Strategies to EXCLUDE from the selector to keep it inside this regime."""
        if not self.allowed_strategies:
            return set(ALL_STRATEGIES)
        return set(ALL_STRATEGIES) - set(self.allowed_strategies)


def _direction(hint: Optional[str]) -> str:
    h = (hint or "").strip().lower()
    if h in ("bullish", "very bullish", "ce", "buy", "up"):
        return "BULLISH"
    if h in ("bearish", "very bearish", "pe", "sell", "down"):
        return "BEARISH"
    return "NEUTRAL"


class RegimeClassifier:
    def __init__(self, config: dict):
        self.cfg = ((config or {}).get("regime") or {})
        self.gru_classifier = GRUClassifier(seed=42)

    def classify(self, *, day_quality: str, vix: float = 0.0,
                 is_expiry_day: bool = False, dte: Optional[int] = None,
                 event_today: Optional[str] = None,
                 days_to_next_event: Optional[int] = None,
                 direction_hint: Optional[str] = None,
                 gap_pct: Optional[float] = None,
                 df: Optional[pd.DataFrame] = None) -> RegimeResult:

        # Ensembled day quality using 60% rule-based and 40% GRU probabilities
        if df is not None and not df.empty:
            # Rule-based probabilities
            if day_quality == "TRENDING":
                p_rule = np.array([0.8, 0.1, 0.1])
            elif day_quality == "RANGE":
                p_rule = np.array([0.1, 0.8, 0.1])
            else:
                p_rule = np.array([0.1, 0.1, 0.8])

            # GRU probabilities
            try:
                X = extract_gru_features(df, seq_len=15)
                p_gru = self.gru_classifier.predict_proba(X)
            except Exception as e:
                logging.warning(f"RegimeClassifier: GRU prediction failed: {e}")
                p_gru = p_rule

            # Combined probabilities
            p_combined = 0.6 * p_rule + 0.4 * p_gru
            pred_idx = np.argmax(p_combined)
            classes = ["TRENDING", "RANGE", "UNCLEAR"]
            ensembled_dq = classes[pred_idx]
            
            # Log the ensembling results
            logging.info(
                f"[Regime-Ensemble] Rule-based={day_quality} ({p_rule[pred_idx]:.2f}) | "
                f"GRU={classes[np.argmax(p_gru)]} ({p_gru[np.argmax(p_gru)]:.2f}) | "
                f"Ensembled={ensembled_dq} ({p_combined[pred_idx]:.2f})"
            )
            day_quality = ensembled_dq

        require_clean   = bool(self.cfg.get("require_clean_regime", True))
        pre_event_days  = int(self.cfg.get("pre_event_days", 3))
        sit_out_pre     = bool(self.cfg.get("sit_out_pre_event", True))
        expiry_dte      = int(self.cfg.get("expiry_dte_threshold", 1))
        post_event_wait = str(self.cfg.get("post_event_wait_until", "10:30"))
        direction       = _direction(direction_hint)
        vix_s = f"VIX {vix:.1f}" if vix else "VIX n/a"

        # 1) EXPIRY — overrides everything (0–1 DTE gamma environment).
        if is_expiry_day or (dte is not None and dte <= expiry_dte):
            return RegimeResult(
                regime="EXPIRY", direction=direction, clean=True, sit_out=False,
                allowed_strategies=_EXPIRY,
                reason=f"Expiry pressure (DTE≈{0 if is_expiry_day else dte}) — gamma scalp only ({vix_s}).",
            )

        # 2) POST_EVENT — today is an event day → wait, then trade the confirmed move.
        if event_today:
            return RegimeResult(
                regime="POST_EVENT", direction=direction, clean=True, sit_out=False,
                allowed_strategies=_POST_EVENT, entry_not_before=post_event_wait,
                reason=(f"Event day ({event_today}) — wait-and-trade after {post_event_wait}; "
                        f"avoid the opening chaos / IV crush ({vix_s})."),
            )

        # 3) PRE_EVENT — a known event is near. Buy-only can't run the straddle, so sit out.
        if days_to_next_event is not None and 0 < days_to_next_event <= pre_event_days:
            return RegimeResult(
                regime="PRE_EVENT", direction=direction, clean=True,
                sit_out=sit_out_pre,
                allowed_strategies=() if sit_out_pre else _DIRECTIONAL,
                reason=(f"Pre-event accumulation — major event in {days_to_next_event} day(s). "
                        + ("Buy-only has no straddle here → sitting out." if sit_out_pre
                           else f"Directional only, {vix_s}.")),
            )

        # 4) TRENDING — directional momentum buying. The family is VIX-aware:
        #    low-vol grinds favour VWAP-anchored plays over CPR/trend breakouts.
        if day_quality == "TRENDING":
            low_vix = float(self.cfg.get("low_vix_threshold", 16))
            if vix and 0 < vix < low_vix:
                fam, tag = _DIRECTIONAL_LOWVOL, "low-vol grind: VWAP-anchored"
            else:
                fam, tag = _DIRECTIONAL, "directional ATM buys"
            return RegimeResult(
                regime="TRENDING", direction=direction, clean=True, sit_out=False,
                allowed_strategies=fam,
                reason=f"Trending market ({direction.title()}, {vix_s}) — {tag}.",
            )

        # 5) RANGE — wait for a breakout; no naked buys inside the range.
        if day_quality == "RANGE":
            return RegimeResult(
                regime="RANGE", direction=direction, clean=True, sit_out=False,
                allowed_strategies=_BREAKOUT,
                reason=f"Range-bound ({vix_s}) — breakout-watch only; no naked buys inside the range.",
            )

        # 6) UNCLEAR — choppy / undefined → no clean regime.
        return RegimeResult(
            regime="UNCLEAR", direction=direction, clean=False,
            sit_out=require_clean, allowed_strategies=(),
            reason=(f"No clean regime (day_quality={day_quality or 'UNKNOWN'}, {vix_s}) — "
                    + ("standing down; forcing trades into chop bleeds theta + costs."
                       if require_clean else "proceeding with caution (require_clean_regime off).")),
        )
