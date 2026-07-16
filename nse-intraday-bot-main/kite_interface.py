"""
Kite API Abstraction Layer
==========================

This module provides the single integration point for Zerodha Kite Connect.
When you bring your Kite API credentials, you change ONE thing:
    switch from PaperKite → LiveKite in the orchestrator.

Architecture:
    KiteInterface (ABC)
    ├── PaperKite    — full simulation, no credentials needed
    └── LiveKite     — wraps real KiteConnect SDK

PaperKite provides:
    - Simulated instrument lists (NIFTY options with realistic strikes)
    - Simulated LTP that drifts randomly around a base price
    - Virtual order book with order IDs, fills, and position tracking
    - Virtual margins/capital tracking
    - Full compatibility with the orchestrator's API surface

Usage:
    # Paper trading (default — no Kite API needed):
    kite = PaperKite(initial_capital=15000)

    # Live trading (when you have credentials):
    kite = LiveKite(api_key="xxx", api_secret="yyy")
    kite.set_access_token("zzz")
"""

from __future__ import annotations

import datetime
import logging
import math
import random
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Abstract Interface
# ─────────────────────────────────────────────────────────────────────────────

class KiteInterface(ABC):
    """
    Abstract interface for all Kite API operations used by the trading bot.

    Every method signature mirrors the KiteConnect SDK so downstream code
    (agents.py, trading_bot.py, pcr_feed.py, etc.) doesn't need any changes.
    """

    # Exchange constants (match KiteConnect SDK)
    EXCHANGE_NSE = "NSE"
    EXCHANGE_NFO = "NFO"
    EXCHANGE_BSE = "BSE"

    # Transaction types
    TRANSACTION_TYPE_BUY = "BUY"
    TRANSACTION_TYPE_SELL = "SELL"

    # Order types
    ORDER_TYPE_MARKET = "MARKET"
    ORDER_TYPE_LIMIT = "LIMIT"
    ORDER_TYPE_SLM = "SL-M"
    ORDER_TYPE_SL = "SL"

    # Product types
    PRODUCT_MIS = "MIS"
    PRODUCT_NRML = "NRML"
    PRODUCT_CNC = "CNC"

    @abstractmethod
    def set_access_token(self, access_token: str) -> None:
        """Set the session access token."""
        ...

    @abstractmethod
    def login_url(self) -> str:
        """Return the Kite login URL for token generation."""
        ...

    @abstractmethod
    def generate_session(self, request_token: str, api_secret: str) -> dict:
        """Exchange request_token for an access_token."""
        ...

    @abstractmethod
    def profile(self) -> dict:
        """Return user profile. Used for token validation."""
        ...

    @abstractmethod
    def margins(self) -> dict:
        """Return account margins/capital."""
        ...

    @abstractmethod
    def ltp(self, instruments: str | list[str]) -> dict:
        """
        Get last traded prices.
        instruments: "NSE:NIFTY 50" or ["NSE:NIFTY 50", "NFO:NIFTY..."]
        Returns: {"NSE:NIFTY 50": {"last_price": 24500.0, ...}, ...}
        """
        ...

    @abstractmethod
    def quote(self, instruments: str | list[str]) -> dict:
        """Get full quotes (OHLC, OI, volume, bid/ask)."""
        ...

    @abstractmethod
    def historical_data(
        self, instrument_token: int, from_date, to_date,
        interval: str, continuous: bool = False, oi: bool = False
    ) -> list[dict]:
        """Fetch historical OHLCV bars."""
        ...

    @abstractmethod
    def instruments(self, exchange: str) -> list[dict]:
        """Download the full instrument list for an exchange."""
        ...

    @abstractmethod
    def place_order(self, **params) -> str:
        """Place an order. Returns order_id."""
        ...

    @abstractmethod
    def modify_order(self, variety: str, order_id: str, **params) -> str:
        """Modify an existing order."""
        ...

    @abstractmethod
    def cancel_order(self, variety: str, order_id: str) -> str:
        """Cancel an order."""
        ...

    @abstractmethod
    def orders(self) -> list[dict]:
        """Get all orders for the day."""
        ...

    @abstractmethod
    def order_history(self, order_id: str) -> list[dict]:
        """Get the history/lifecycle of a specific order."""
        ...

    @abstractmethod
    def positions(self) -> dict:
        """Get current positions. Returns {"net": [...], "day": [...]}."""
        ...


# ─────────────────────────────────────────────────────────────────────────────
# PaperKite — Full Paper Trading Simulation
# ─────────────────────────────────────────────────────────────────────────────

class PaperKite(KiteInterface):
    """
    Complete paper trading implementation. No Zerodha account needed.

    Simulates:
    - NIFTY 50 index with realistic price movement
    - NFO option chain with multiple strikes and expiries
    - Order placement, fills, cancellation
    - Position tracking and margin management
    - LTP that drifts realistically over time

    Use this to develop, test, and validate the full bot pipeline
    without risking any real capital.
    """

    def __init__(self, initial_capital: float = 15000.0, underlying_base: float = 24500.0):
        self._capital = float(initial_capital)
        self._initial_capital = float(initial_capital)
        self._access_token: str | None = None
        self._base_price = float(underlying_base)
        # Simulated price drift state
        self._price_drift = 0.0
        self._last_tick_time = time.time()
        # Order and position tracking
        self._orders: dict[str, dict] = {}  # order_id -> order_dict
        self._positions: list[dict] = []    # list of position dicts
        self._used_margin: float = 0.0
        # Instrument cache
        self._nse_instruments: list[dict] | None = None
        self._nfo_instruments: list[dict] | None = None

        logger.info(
            f"[PaperKite] Initialized with ₹{initial_capital:,.0f} capital, "
            f"NIFTY base ≈ {underlying_base:,.0f}"
        )

    # ── Auth ──────────────────────────────────────────────────────────────

    def set_access_token(self, access_token: str) -> None:
        self._access_token = access_token
        logger.info("[PaperKite] Access token set (paper mode — token is symbolic).")

    def login_url(self) -> str:
        return "https://kite.zerodha.com/connect/login?v=3&api_key=PAPER_MODE"

    def generate_session(self, request_token: str, api_secret: str) -> dict:
        token = f"paper_{uuid.uuid4().hex[:16]}"
        self._access_token = token
        return {
            "access_token": token,
            "user_id": "PAPER01",
            "user_name": "Paper Trader",
        }

    def profile(self) -> dict:
        return {
            "user_id": "PAPER01",
            "user_name": "Paper Trader",
            "email": "paper@localhost",
            "user_type": "individual",
            "broker": "ZERODHA",
        }

    # ── Margins ───────────────────────────────────────────────────────────

    def margins(self) -> dict:
        available = self._capital - self._used_margin
        return {
            "equity": {
                "available": {
                    "live_balance": self._capital,
                    "cash": available,
                    "net": available,
                },
                "utilised": {
                    "debits": self._used_margin,
                },
            }
        }

    # ── Price Simulation ──────────────────────────────────────────────────

    def _current_nifty_price(self) -> float:
        """
        Simulated NIFTY price that drifts realistically.
        Uses a mean-reverting random walk with:
        - Small per-tick drift (mimics market microstructure)
        - Mean reversion to base (prevents runaway prices)
        - Bounded volatility (~0.02% per tick ≈ ~12 pts on NIFTY)
        """
        now = time.time()
        dt = min(now - self._last_tick_time, 60.0)  # cap at 60s
        self._last_tick_time = now

        if dt > 0:
            # Mean-reverting Ornstein-Uhlenbeck-style step
            reversion_speed = 0.001
            vol = 0.0002  # ~0.02% per second → ~5 pts
            noise = random.gauss(0, 1) * vol * math.sqrt(dt)
            reversion = -reversion_speed * self._price_drift * dt
            self._price_drift += noise + reversion

        return round(self._base_price * (1 + self._price_drift), 2)

    def _option_premium(self, strike: float, opt_type: str, spot: float,
                        dte: int = 5) -> float:
        """
        Simplified Black-Scholes-ish premium estimate for simulation.
        Not meant to be accurate — just realistic enough for paper trading.
        """
        moneyness = (spot - strike) / spot
        if opt_type == "CE":
            intrinsic = max(0, spot - strike)
            if moneyness > 0.02:  # deep ITM
                time_value = spot * 0.005 * math.sqrt(max(dte, 0.5))
            elif moneyness > -0.02:  # ATM
                time_value = spot * 0.008 * math.sqrt(max(dte, 0.5))
            else:  # OTM
                time_value = spot * 0.003 * math.sqrt(max(dte, 0.5)) * max(0.1, 1 + moneyness * 10)
        else:  # PE
            intrinsic = max(0, strike - spot)
            neg_moneyness = -moneyness
            if neg_moneyness > 0.02:
                time_value = spot * 0.005 * math.sqrt(max(dte, 0.5))
            elif neg_moneyness > -0.02:
                time_value = spot * 0.008 * math.sqrt(max(dte, 0.5))
            else:
                time_value = spot * 0.003 * math.sqrt(max(dte, 0.5)) * max(0.1, 1 + neg_moneyness * 10)

        premium = intrinsic + time_value
        # Add small random noise (bid-ask simulation)
        premium *= (1 + random.uniform(-0.02, 0.02))
        return round(max(0.05, premium), 2)

    # ── LTP / Quote ───────────────────────────────────────────────────────

    def ltp(self, instruments: str | list[str]) -> dict:
        if isinstance(instruments, str):
            instruments = [instruments]

        result = {}
        spot = self._current_nifty_price()

        for inst in instruments:
            key = str(inst)
            if "NIFTY 50" in key or "NIFTY50" in key or key == "NSE:NIFTY 50":
                result[key] = {"instrument_token": 256, "last_price": spot}
            elif "INDIA VIX" in key:
                # Simulated VIX around 14-18 (normal range)
                vix = 15.5 + random.uniform(-1.5, 1.5)
                result[key] = {"instrument_token": 264, "last_price": round(vix, 2)}
            elif "NFO:" in key:
                # Parse option symbol to get strike and type
                symbol = key.replace("NFO:", "")
                price = self._simulate_option_price(symbol, spot)
                result[key] = {"instrument_token": hash(key) & 0xFFFFFF, "last_price": price}
            else:
                # Generic: use NIFTY spot
                result[key] = {"instrument_token": hash(key) & 0xFFFFFF, "last_price": spot}

        return result

    def _simulate_option_price(self, symbol: str, spot: float) -> float:
        """Extract strike and type from a NIFTY option symbol, return simulated premium."""
        try:
            # Symbols look like: NIFTY2560524500CE or NIFTY26JUN24500PE
            if symbol.endswith("CE"):
                opt_type = "CE"
                strike_str = symbol[:-2]
            elif symbol.endswith("PE"):
                opt_type = "PE"
                strike_str = symbol[:-2]
            else:
                return 100.0  # fallback

            # Extract numeric strike (last 5-6 digits before CE/PE)
            digits = ""
            for ch in reversed(strike_str):
                if ch.isdigit():
                    digits = ch + digits
                else:
                    break
            strike = float(digits) if digits else spot
            return self._option_premium(strike, opt_type, spot)
        except Exception:
            return round(100.0 + random.uniform(-20, 20), 2)

    def quote(self, instruments: str | list[str]) -> dict:
        ltp_data = self.ltp(instruments)
        result = {}
        for key, val in ltp_data.items():
            price = val["last_price"]
            result[key] = {
                **val,
                "ohlc": {
                    "open": round(price * 0.998, 2),
                    "high": round(price * 1.005, 2),
                    "low": round(price * 0.995, 2),
                    "close": price,
                },
                "volume": random.randint(50000, 500000),
                "oi": random.randint(100000, 2000000),
                "depth": {
                    "buy": [{"price": round(price - 0.05 * i, 2), "quantity": random.randint(100, 1000)} for i in range(5)],
                    "sell": [{"price": round(price + 0.05 * i, 2), "quantity": random.randint(100, 1000)} for i in range(5)],
                },
            }
        return result

    # ── Historical Data ───────────────────────────────────────────────────

    def historical_data(
        self, instrument_token: int, from_date, to_date,
        interval: str = "5minute", continuous: bool = False, oi: bool = False
    ) -> list[dict]:
        """Generate synthetic OHLCV bars for backtesting/indicator calculation."""
        bars = []
        spot = self._current_nifty_price()

        # Determine bar count based on interval
        if interval == "day":
            delta = (to_date - from_date).days if hasattr(to_date, 'days') else 30
            num_bars = max(5, min(delta, 500))
            minutes_per_bar = 375  # trading day
        elif interval == "15minute":
            num_bars = 25  # ~1 trading day
            minutes_per_bar = 15
        else:  # 5minute default
            num_bars = 75  # ~1 trading day
            minutes_per_bar = 5

        price = spot * 0.998  # start slightly below current
        now = datetime.datetime.now()

        for i in range(num_bars):
            bar_time = now - datetime.timedelta(minutes=minutes_per_bar * (num_bars - i))
            # Random walk for OHLCV
            change = random.gauss(0, 0.001) * price
            open_p = round(price, 2)
            close_p = round(price + change, 2)
            high_p = round(max(open_p, close_p) + abs(random.gauss(0, 0.0005) * price), 2)
            low_p = round(min(open_p, close_p) - abs(random.gauss(0, 0.0005) * price), 2)
            volume = random.randint(10000, 200000)

            bar = {
                "date": bar_time,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": volume,
            }
            if oi:
                bar["oi"] = random.randint(100000, 2000000)
            bars.append(bar)
            price = close_p

        return bars

    # ── Instruments ───────────────────────────────────────────────────────

    def instruments(self, exchange: str) -> list[dict]:
        """Return simulated instrument list for NSE/NFO."""
        if exchange == "NSE":
            if self._nse_instruments is None:
                self._nse_instruments = self._build_nse_instruments()
            return self._nse_instruments
        elif exchange == "NFO":
            if self._nfo_instruments is None:
                self._nfo_instruments = self._build_nfo_instruments()
            return self._nfo_instruments
        return []

    def _build_nse_instruments(self) -> list[dict]:
        """Build a minimal NSE instrument list with NIFTY 50 and INDIA VIX."""
        return [
            {
                "instrument_token": 256,
                "exchange_token": 26000,
                "tradingsymbol": "NIFTY 50",
                "name": "NIFTY",
                "exchange": "NSE",
                "segment": "NSE-INDICES",
                "instrument_type": "EQ",
                "lot_size": 1,
                "tick_size": 0.05,
                "expiry": None,
                "strike": 0,
            },
            {
                "instrument_token": 264,
                "exchange_token": 26400,
                "tradingsymbol": "INDIA VIX",
                "name": "INDIA VIX",
                "exchange": "NSE",
                "segment": "NSE-INDICES",
                "instrument_type": "EQ",
                "lot_size": 1,
                "tick_size": 0.05,
                "expiry": None,
                "strike": 0,
            },
        ]

    def _build_nfo_instruments(self) -> list[dict]:
        """
        Build a realistic NIFTY NFO instrument list:
        - Current + next month expiries
        - Weekly expiries (next 4 Thursdays)
        - ATM ± 10 strikes (50-point steps) for CE and PE
        - 1 Futures contract per expiry
        """
        instruments = []
        spot = round(self._base_price / 50) * 50  # Round to nearest 50
        today = datetime.date.today()

        # Generate expiry dates (next 4 Thursdays)
        expiries = []
        d = today
        while len(expiries) < 4:
            d += datetime.timedelta(days=1)
            if d.weekday() == 3:  # Thursday
                expiries.append(d)

        token_counter = 10000

        for expiry in expiries:
            # Futures contract
            exp_str = expiry.strftime("%y%b").upper()
            instruments.append({
                "instrument_token": token_counter,
                "exchange_token": token_counter,
                "tradingsymbol": f"NIFTY{exp_str}FUT",
                "name": "NIFTY",
                "exchange": "NFO",
                "segment": "NFO-FUT",
                "instrument_type": "FUT",
                "lot_size": 25,
                "tick_size": 0.05,
                "expiry": expiry,
                "strike": 0,
            })
            token_counter += 1

            # Options: ATM ± 10 strikes × CE/PE
            for offset in range(-10, 11):
                strike = spot + offset * 50
                for opt_type in ("CE", "PE"):
                    # Build symbol: NIFTY2560524500CE format
                    exp_code = expiry.strftime("%y%m%d") if (expiry - today).days <= 7 else expiry.strftime("%y%b").upper()
                    symbol = f"NIFTY{exp_code}{int(strike)}{opt_type}"

                    instruments.append({
                        "instrument_token": token_counter,
                        "exchange_token": token_counter,
                        "tradingsymbol": symbol,
                        "name": "NIFTY",
                        "exchange": "NFO",
                        "segment": "NFO-OPT",
                        "instrument_type": opt_type,
                        "lot_size": 25,
                        "tick_size": 0.05,
                        "expiry": expiry,
                        "strike": float(strike),
                    })
                    token_counter += 1

        logger.info(f"[PaperKite] Built {len(instruments)} simulated NFO instruments.")
        return instruments

    # ── Orders ────────────────────────────────────────────────────────────

    def place_order(self, **params) -> str:
        """Simulate order placement with instant fill for MARKET, near-instant for LIMIT."""
        order_id = f"paper_{uuid.uuid4().hex[:12]}"
        symbol = params.get("tradingsymbol", "UNKNOWN")
        qty = int(params.get("quantity", 0))
        txn_type = params.get("transaction_type", "BUY")
        order_type = params.get("order_type", "MARKET")
        price = float(params.get("price", 0) or 0)
        trigger = float(params.get("trigger_price", 0) or 0)

        # Determine fill price
        spot = self._current_nifty_price()
        if order_type == "MARKET":
            fill_price = self._simulate_option_price(symbol, spot) if "NIFTY" in symbol else spot
            status = "COMPLETE"
        elif order_type in ("LIMIT", "SL", "SL-M"):
            fill_price = price if price > 0 else self._simulate_option_price(symbol, spot)
            status = "COMPLETE" if order_type == "LIMIT" else "TRIGGER PENDING"
        else:
            fill_price = price
            status = "COMPLETE"

        # Add small slippage for realism
        slippage = fill_price * random.uniform(0.001, 0.003)
        if txn_type == "BUY":
            fill_price += slippage
        else:
            fill_price -= slippage
        fill_price = round(max(0.05, fill_price), 2)

        order = {
            "order_id": order_id,
            "tradingsymbol": symbol,
            "exchange": params.get("exchange", "NFO"),
            "transaction_type": txn_type,
            "order_type": order_type,
            "quantity": qty,
            "price": price,
            "trigger_price": trigger,
            "average_price": fill_price if status == "COMPLETE" else 0,
            "filled_quantity": qty if status == "COMPLETE" else 0,
            "pending_quantity": 0 if status == "COMPLETE" else qty,
            "status": status,
            "variety": params.get("variety", "regular"),
            "product": params.get("product", "MIS"),
            "placed_at": datetime.datetime.now().isoformat(),
        }
        self._orders[order_id] = order

        # Update margin and positions on fill
        if status == "COMPLETE":
            self._update_position(order)

        logger.info(
            f"[PaperKite] Order {order_id}: {txn_type} {qty}x {symbol} "
            f"@ ₹{fill_price:.2f} [{status}]"
        )
        return order_id

    def modify_order(self, variety: str, order_id: str, **params) -> str:
        if order_id in self._orders:
            order = self._orders[order_id]
            for key, val in params.items():
                if key in order:
                    order[key] = val
            logger.info(f"[PaperKite] Modified order {order_id}: {params}")
        return order_id

    def cancel_order(self, variety: str, order_id: str) -> str:
        if order_id in self._orders:
            self._orders[order_id]["status"] = "CANCELLED"
            logger.info(f"[PaperKite] Cancelled order {order_id}")
        return order_id

    def orders(self) -> list[dict]:
        return list(self._orders.values())

    def order_history(self, order_id: str) -> list[dict]:
        order = self._orders.get(order_id)
        if not order:
            return []
        return [order]

    def _update_position(self, order: dict) -> None:
        """Track positions and margin after a fill."""
        symbol = order["tradingsymbol"]
        qty = order["filled_quantity"]
        price = order["average_price"]
        txn_type = order["transaction_type"]

        # Find existing position
        existing = None
        for pos in self._positions:
            if pos["tradingsymbol"] == symbol:
                existing = pos
                break

        if existing:
            if txn_type == "BUY":
                existing["quantity"] += qty
                existing["buy_quantity"] += qty
                existing["buy_price"] = price
            else:
                existing["quantity"] -= qty
                existing["sell_quantity"] += qty
                existing["sell_price"] = price
                # Release margin on sell
                self._used_margin = max(0, self._used_margin - price * qty)
        else:
            net_qty = qty if txn_type == "BUY" else -qty
            self._positions.append({
                "tradingsymbol": symbol,
                "exchange": order["exchange"],
                "product": order["product"],
                "quantity": net_qty,
                "average_price": price,
                "last_price": price,
                "pnl": 0,
                "buy_quantity": qty if txn_type == "BUY" else 0,
                "sell_quantity": qty if txn_type == "SELL" else 0,
                "buy_price": price if txn_type == "BUY" else 0,
                "sell_price": price if txn_type == "SELL" else 0,
            })
            if txn_type == "BUY":
                self._used_margin += price * qty

    def positions(self) -> dict:
        # Update last_price and PnL for each position
        spot = self._current_nifty_price()
        for pos in self._positions:
            symbol = pos["tradingsymbol"]
            pos["last_price"] = self._simulate_option_price(symbol, spot)
            if pos["quantity"] > 0:
                pos["pnl"] = round((pos["last_price"] - pos["average_price"]) * pos["quantity"], 2)
            elif pos["quantity"] < 0:
                pos["pnl"] = round((pos["average_price"] - pos["last_price"]) * abs(pos["quantity"]), 2)
            else:
                # Closed position — PnL = (sell - buy) * qty
                if pos["buy_quantity"] > 0:
                    pos["pnl"] = round(
                        (pos["sell_price"] - pos["buy_price"]) * pos["buy_quantity"], 2
                    )

        return {
            "net": [p for p in self._positions if p["quantity"] != 0],
            "day": self._positions,
        }


# ─────────────────────────────────────────────────────────────────────────────
# LiveKite — Thin Wrapper Around Real KiteConnect
# ─────────────────────────────────────────────────────────────────────────────

class LiveKite(KiteInterface):
    """
    Production wrapper around the real KiteConnect SDK.

    Usage:
        kite = LiveKite(api_key="your_api_key")
        # ... authenticate via generate_session() or set_access_token() ...
        # Then pass `kite` to TradingBotOrchestrator just like KiteConnect.

    This is the class you switch to when you bring your Zerodha credentials.
    All methods delegate to the underlying KiteConnect instance.
    """

    def __init__(self, api_key: str, api_secret: str = "", timeout: int = 120):
        try:
            from kiteconnect import KiteConnect
        except ImportError:
            raise ImportError(
                "kiteconnect package is required for LiveKite. "
                "Install it with: pip install kiteconnect"
            )
        self._kc = KiteConnect(api_key=api_key, timeout=timeout)
        self._api_secret = api_secret
        self._api_key = api_key

    def set_access_token(self, access_token: str) -> None:
        self._kc.set_access_token(access_token)

    def login_url(self) -> str:
        return self._kc.login_url()

    def generate_session(self, request_token: str, api_secret: str) -> dict:
        return self._kc.generate_session(request_token, api_secret)

    def profile(self) -> dict:
        return self._kc.profile()

    def margins(self) -> dict:
        return self._kc.margins()

    def ltp(self, instruments: str | list[str]) -> dict:
        return self._kc.ltp(instruments)

    def quote(self, instruments: str | list[str]) -> dict:
        return self._kc.quote(instruments)

    def historical_data(
        self, instrument_token: int, from_date, to_date,
        interval: str, continuous: bool = False, oi: bool = False
    ) -> list[dict]:
        return self._kc.historical_data(
            instrument_token, from_date, to_date, interval,
            continuous=continuous, oi=oi
        )

    def instruments(self, exchange: str) -> list[dict]:
        return self._kc.instruments(exchange)

    def place_order(self, **params) -> str:
        return self._kc.place_order(**params)

    def modify_order(self, variety: str, order_id: str, **params) -> str:
        return self._kc.modify_order(variety=variety, order_id=order_id, **params)

    def cancel_order(self, variety: str, order_id: str) -> str:
        return self._kc.cancel_order(variety=variety, order_id=order_id)

    def orders(self) -> list[dict]:
        return self._kc.orders()

    def order_history(self, order_id: str) -> list[dict]:
        return self._kc.order_history(order_id)

    def positions(self) -> dict:
        return self._kc.positions()


# ─────────────────────────────────────────────────────────────────────────────
# Factory — Picks the right implementation based on config
# ─────────────────────────────────────────────────────────────────────────────

# Global reference to the active kite client (needed by agents.py workers)
_ACTIVE_KITE: KiteInterface | None = None


def get_active_kite() -> KiteInterface | None:
    """Return the active KiteInterface instance created by create_kite."""
    return _ACTIVE_KITE


def create_kite(config: dict) -> KiteInterface:
    """
    Factory function that creates the appropriate Kite implementation.

    - If zerodha.api_key is present and non-empty → LiveKite
    - Otherwise → PaperKite

    This is the SINGLE ENTRY POINT. When you bring your Kite API credentials,
    just fill in .env and this function automatically switches to live mode.
    """
    global _ACTIVE_KITE
    zerodha_cfg = config.get("zerodha", {})
    api_key = (zerodha_cfg.get("api_key") or "").strip()
    api_secret = (zerodha_cfg.get("api_secret") or "").strip()
    access_token = (zerodha_cfg.get("access_token") or "").strip()

    # Check if we have real credentials (not just ${PLACEHOLDER} patterns)
    has_credentials = (
        api_key
        and not api_key.startswith("${")
        and api_secret
        and not api_secret.startswith("${")
    )

    if has_credentials:
        logger.info("[KiteFactory] Real API credentials detected → LiveKite mode.")
        kite = LiveKite(api_key=api_key, api_secret=api_secret)
        if access_token and not access_token.startswith("${"):
            kite.set_access_token(access_token)
        _ACTIVE_KITE = kite
        return kite
    else:
        # Determine initial capital from config risk tiers
        initial_capital = 15000.0  # default
        tiers = config.get("risk_tiers", [])
        if tiers:
            # Use first tier's max_capital as hint, or default
            first_max = tiers[0].get("max_capital")
            if first_max and isinstance(first_max, (int, float)):
                initial_capital = min(first_max, 15000.0)

        logger.info(
            f"[KiteFactory] No Kite credentials found → PaperKite mode "
            f"(₹{initial_capital:,.0f} virtual capital)."
        )
        kite = PaperKite(initial_capital=initial_capital)
        _ACTIVE_KITE = kite
        return kite
