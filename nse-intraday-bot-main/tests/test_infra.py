import datetime
from infra import tick_round, estimate_options_cost, risk_pct_for_capital, is_nse_holiday

def test_tick_round():
    # NFO tick is 0.05
    assert tick_round(100.02) == 100.00
    assert tick_round(100.03) == 100.05
    assert tick_round(100.0249) == 100.00
    assert tick_round(100.025) == 100.00  # Banker's rounding rounds 2000.5 to 2000
    assert tick_round(100.026) == 100.05
    # tick size 0.10
    assert tick_round(100.06, 0.10) == 100.10
    # tick size 0.01
    assert tick_round(100.023, 0.01) == 100.02

def test_estimate_options_cost():
    # Test typical NFO option transaction costs
    cost_breakdown = estimate_options_cost(buy_value=10000, sell_value=12000)
    assert isinstance(cost_breakdown, dict)
    assert "total" in cost_breakdown
    assert cost_breakdown["total"] > 0
    # Brokerage should be ₹40 (₹20 per side, 2 orders)
    assert cost_breakdown["brokerage"] == 40.0

def test_risk_pct_for_capital():
    config = {
        "risk_tiers": [
            {"max_capital": 25000, "risk_pct": 5.0},
            {"max_capital": 100000, "risk_pct": 3.0},
            {"max_capital": None, "risk_pct": 1.0}
        ]
    }
    # capital < 25000 -> 5.0%
    assert risk_pct_for_capital(20000, config) == 5.0
    # 25000 <= capital < 100000 -> 3.0%
    assert risk_pct_for_capital(50000, config) == 3.0
    # capital >= 100000 -> 1.0%
    assert risk_pct_for_capital(150000, config) == 1.0

def test_is_nse_holiday():
    # Christmas 2026 is a holiday (configured in infra.py)
    holiday = datetime.date(2026, 12, 25)
    assert is_nse_holiday(holiday) is True

    # A typical non-holiday date
    non_holiday = datetime.date(2026, 12, 24)
    assert is_nse_holiday(non_holiday) is False
