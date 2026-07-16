import math
import numpy as np
import pandas as pd
import pytest

from option_chain import (
    black_scholes_price,
    greeks,
    implied_vol,
    realized_vol,
    select_by_delta,
    passes_liquidity
)

def test_black_scholes_price_and_greeks():
    spot = 24500.0
    strike = 24500.0
    T = 7.0 / 365.0  # 1 week DTE
    rate = 0.07
    sigma = 0.15  # 15% IV
    
    # CE pricing
    ce_price = black_scholes_price(spot, strike, T, rate, sigma, "CE")
    assert ce_price > 0.0
    
    # Greeks CE
    ce_greeks = greeks(spot, strike, T, rate, sigma, "CE")
    assert ce_greeks["delta"] > 0.4 and ce_greeks["delta"] < 0.6
    assert ce_greeks["gamma"] > 0.0
    assert ce_greeks["theta"] < 0.0
    assert ce_greeks["vega"] > 0.0
    
    # PE pricing
    pe_price = black_scholes_price(spot, strike, T, rate, sigma, "PE")
    assert pe_price > 0.0
    
    # Greeks PE
    pe_greeks = greeks(spot, strike, T, rate, sigma, "PE")
    assert pe_greeks["delta"] < -0.4 and pe_greeks["delta"] > -0.6

def test_implied_vol_solver():
    spot = 24500.0
    strike = 24600.0
    T = 10.0 / 365.0
    rate = 0.07
    original_iv = 0.18
    
    # 1. Price the option
    market_price = black_scholes_price(spot, strike, T, rate, original_iv, "CE")
    
    # 2. Solve for IV
    solved_iv = implied_vol(market_price, spot, strike, T, rate, "CE")
    
    assert solved_iv is not None
    assert pytest.approx(solved_iv, abs=1e-3) == original_iv

def test_realized_vol():
    # Construct steady upward trending close series
    closes = pd.Series([100.0 * (1.01 ** i) for i in range(21)])
    vol = realized_vol(closes, lookback_days=20)
    assert vol is not None
    assert vol > 0.0
    
    # Mismatched/insufficient rows should return None
    assert realized_vol(closes, lookback_days=50) is None

def test_select_by_delta():
    # Create mock chain DataFrame
    data = [
        {"tradingsymbol": "OPT1", "instrument_type": "CE", "delta": 0.65},
        {"tradingsymbol": "OPT2", "instrument_type": "CE", "delta": 0.48},
        {"tradingsymbol": "OPT3", "instrument_type": "CE", "delta": 0.35},
        {"tradingsymbol": "OPT4", "instrument_type": "PE", "delta": -0.50},
    ]
    df = pd.DataFrame(data)
    
    # Select CE with delta between 0.40 and 0.55
    selected = select_by_delta(df, "CE", delta_low=0.40, delta_high=0.55)
    assert selected is not None
    assert selected["tradingsymbol"] == "OPT2"

def test_passes_liquidity():
    # Passes all gates
    row_pass = pd.Series({"spread_pct": 0.5, "oi": 5000, "age_seconds": 10.0})
    ok, reason = passes_liquidity(row_pass, max_spread_pct=1.0, min_oi=1000, max_age_seconds=60.0)
    assert ok is True
    assert reason is None
    
    # Fails spread gate
    row_fail_spread = pd.Series({"spread_pct": 2.5, "oi": 5000, "age_seconds": 10.0})
    ok, reason = passes_liquidity(row_fail_spread, max_spread_pct=1.0, min_oi=1000, max_age_seconds=60.0)
    assert ok is False
    assert "spread" in reason
    
    # Fails OI gate
    row_fail_oi = pd.Series({"spread_pct": 0.5, "oi": 500, "age_seconds": 10.0})
    ok, reason = passes_liquidity(row_fail_oi, max_spread_pct=1.0, min_oi=1000, max_age_seconds=60.0)
    assert ok is False
    assert "OI" in reason
    
    # Fails age gate
    row_fail_age = pd.Series({"spread_pct": 0.5, "oi": 5000, "age_seconds": 120.0})
    ok, reason = passes_liquidity(row_fail_age, max_spread_pct=1.0, min_oi=1000, max_age_seconds=60.0)
    assert ok is False
    assert "age" in reason
