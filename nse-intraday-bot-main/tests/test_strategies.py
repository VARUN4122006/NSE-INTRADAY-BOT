import pandas as pd
from strategy_factory import get_strategy

def test_momentum_vwap_rsi_buy():
    # Instantiate the strategy
    strategy = get_strategy("Momentum_VWAP_RSI", None, {})
    
    # Create synthetic day dataframe with index 1
    day_df = pd.DataFrame([
        {"close": 100.0, "vwap": 100.0, "rsi": 50.0},
        {"close": 102.0, "vwap": 100.0, "rsi": 60.0} # close > vwap and rsi > 55
    ])
    
    # Under bullish sentiment, signal should be BUY
    signal = strategy.generate_signals(day_df, "Bullish", index=1, vix=15.0)
    assert signal == "BUY"
    
    # Under bearish sentiment, it should be HOLD
    signal = strategy.generate_signals(day_df, "Bearish", index=1, vix=15.0)
    assert signal == "HOLD"

def test_ema_cross_rsi_hold_no_crossover():
    strategy = get_strategy("EMA_Cross_RSI", None, {})
    
    # ema_9 (101.0) > ema_15 (100.0), close (102.0) > ema_50 (98.0), rsi (55.0) > 50
    # But it is not a fresh crossover or we just test normal conditions.
    # Wait, EMACrossRSIStrategy is defined as:
    # is_trending_up = ema_9 > ema_15
    # is_confirmed_up = rsi > 50 and close > ema_9
    # close > ema_50
    # Let's check:
    # We need at least lookback_period + 1 (6) bars, so 7 bars total.
    # We will simulate a crossover on bar 5 (ema_9 goes from 99 to 101, ema_15 stays 100).
    day_df = pd.DataFrame([
        {"close": 97.0, "ema_9": 99.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 45.0},
        {"close": 97.0, "ema_9": 99.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 45.0},
        {"close": 97.0, "ema_9": 99.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 45.0},
        {"close": 97.0, "ema_9": 99.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 45.0},
        {"close": 97.0, "ema_9": 99.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 45.0},
        {"close": 102.0, "ema_9": 101.0, "ema_15": 100.0, "ema_50": 98.0, "rsi": 55.0}, # Crossover bar
        {"close": 102.0, "ema_9": 101.5, "ema_15": 100.0, "ema_50": 98.0, "rsi": 56.0} # trending state post crossover
    ])
    
    # Verify bullish crossover triggers BUY
    signal = strategy.generate_signals(day_df, "Bullish", index=6, vix=15.0)
    assert signal == "BUY"

    # If close is below ema_50, should be HOLD
    day_df.loc[6, "close"] = 97.0
    signal = strategy.generate_signals(day_df, "Bullish", index=6, vix=15.0)
    assert signal == "HOLD"
