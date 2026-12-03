"""
Groww Trade API Abstraction Layer
==================================

This module provides the single integration point for Groww Trade API.
It replaces the previous Zerodha Kite Connect integration.

When you bring your Groww API key, you change ONE thing:
    switch from PaperGroww → LiveGroww in the orchestrator.

Architecture:
    GrowwInterface (ABC)
    ├── PaperGroww   — full simulation, no credentials needed
    └── LiveGroww    — read-only Groww market-data adapter

PaperGroww provides:
    - Simulated instrument lists (NIFTY options with realistic strikes)
    - Simulated LTP that drifts randomly around a base price
    - Virtual order book with order IDs, fills, and position tracking
    - Virtual margins/capital tracking
    - Full compatibility with the orchestrator's API surface

LiveGroww provides:
    - Real LTP/quote via Groww REST API (GET /v1/live-data/quote)
    - Real historical OHLCV via Groww REST API (GET /v1/historical/candle/range)
    - Real instrument master and F&O contracts
    - Read-only Groww holdings, positions, and margin details
    - No access to Groww order-book or order-mutation operations

Usage:
    # Paper trading (default — no Groww API needed):
    groww = PaperGroww(initial_capital=15000)

    # Live trading (when you have Groww API key):
    groww = LiveGroww(api_key="your_groww_api_key")
"""

from __future__ import annotations

import datetime
import logging
import math
import os
import random
import threading
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Callable, NamedTuple, NoReturn

import requests

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Groww exception classes with names shared by the existing broker handlers.
# ---------------------------------------------------------------------------

class GrowwException(Exception):
    """Base Groww API exception."""

class TokenException(GrowwException):
    """Raised when the Groww access token is invalid or expired."""

class InputException(GrowwException):
    """Raised when an API request has invalid parameters."""

class NetworkException(GrowwException):
    """Raised on transient network / timeout errors."""

class DataException(GrowwException):
    """Raised when Groww returns no data or an unexpected payload."""

class PermissionException(GrowwException):
    """Raised when the API key lacks required permissions."""

class GrowwAuthConfigurationError(TokenException):
    """Raised when Groww credentials or the selected authentication mode are invalid."""

class GrowwMarketDataOnlyError(PermissionException):
    """Raised when code attempts a non-market-data Groww operation."""

class GrowwOrderBlockedError(GrowwMarketDataOnlyError):
    """Raised whenever an order mutation is attempted against Groww."""


def guard_no_live_order(operation: str) -> NoReturn:
    """Fail closed for every attempted Groww order mutation."""
    raise GrowwOrderBlockedError(
        f"Blocked Groww {operation}: this integration is read-only and cannot send orders."
    )


# Convenience namespace so callers can do `from groww_interface import exceptions`
class exceptions:  # noqa: N801
    GrowwException   = GrowwException
    TokenException   = TokenException
    InputException   = InputException
    NetworkException = NetworkException
    DataException    = DataException
    PermissionException = PermissionException
    GrowwAuthConfigurationError = GrowwAuthConfigurationError
    GrowwMarketDataOnlyError = GrowwMarketDataOnlyError
    GrowwOrderBlockedError = GrowwOrderBlockedError


_IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30), name="IST")
_GROWW_CLIENT: Any = None
_GROWW_ACCESS_TOKEN: str | None = None
_GROWW_TOKEN_EXPIRES_AT: datetime.datetime | None = None
_GROWW_AUTH_LOCK = threading.RLock()
_GROWW_INSTRUMENTS_LOCK = threading.RLock()
_GROWW_INSTRUMENTS_DATE: datetime.date | None = None
_GROWW_INSTRUMENTS: list[dict[str, Any]] = []
_FNO_INSTRUMENTS_DATE: datetime.date | None = None
_FNO_INSTRUMENTS: list[dict[str, Any]] = []

_GROWW_READ_METHODS = frozenset({
    "get_user_profile",
    "get_all_instruments",
    "get_ltp",
    "get_quote",
    "get_ohlc",
    "get_historical_candles",
    "get_historical_candle_data",
    "get_expiries",
    "get_contracts",
    "get_holdings_for_user",
    "get_positions_for_user",
    "get_available_margin_details",
})
_GROWW_ORDER_METHODS = frozenset({
    "place_order",
    "modify_order",
    "cancel_order",
    "create_smart_order",
    "modify_smart_order",
    "cancel_smart_order",
})


class _ReadOnlyGrowwSDKClient:
    """Expose authentication, market data, and read-only account methods only."""

    def __init__(self, client: Any):
        self.__client = client

    def __getattr__(self, name: str) -> Any:
        if name in _GROWW_ORDER_METHODS:
            guard_no_live_order(name)
        if name in _GROWW_READ_METHODS:
            return getattr(self.__client, name)
        if name.startswith(("SEGMENT_", "EXCHANGE_", "CANDLE_INTERVAL_")):
            return getattr(self.__client, name)
        raise GrowwMarketDataOnlyError(
            f"Groww SDK method {name!r} is unavailable in market-data-only mode."
        )


def _is_auth_error(error: Exception) -> bool:
    response = getattr(error, "response", None)
    status_code = (
        getattr(error, "status_code", None)
        or getattr(response, "status_code", None)
        or getattr(error, "code", None)
    )
    if str(status_code) == "401":
        return True
    message = str(error).lower()
    return any(
        marker in message
        for marker in (
            "401",
            "unauthorized",
            "invalid access token",
            "token expired",
            "authentication failed",
            "auth failed",
            "invalid api key",
            "invalid totp",
        )
    )


def _next_token_expiry(now: datetime.datetime | None = None) -> datetime.datetime:
    now = now or datetime.datetime.now(_IST)
    expiry = now.replace(hour=6, minute=0, second=0, microsecond=0)
    if now >= expiry:
        expiry += datetime.timedelta(days=1)
    return expiry


def _groww_config_value(config: dict[str, Any] | None, env_name: str, config_name: str) -> str:
    value = os.getenv(env_name, "").strip()
    if not value and config:
        groww_config = config.get("groww") or {}
        configured = groww_config.get(config_name, "")
        value = str(configured or "").strip()
    return "" if value.startswith("${") else value


def _load_groww_environment() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(os.path.join(os.path.dirname(__file__), ".env"), override=False)
    except ImportError:
        pass


def _cache_groww_client(client: Any, access_token: str) -> Any:
    global _GROWW_CLIENT, _GROWW_ACCESS_TOKEN, _GROWW_TOKEN_EXPIRES_AT
    _GROWW_CLIENT = (
        client if isinstance(client, _ReadOnlyGrowwSDKClient)
        else _ReadOnlyGrowwSDKClient(client)
    )
    _GROWW_ACCESS_TOKEN = access_token
    _GROWW_TOKEN_EXPIRES_AT = _next_token_expiry()
    return _GROWW_CLIENT


def get_groww_client(
    config: dict[str, Any] | None = None,
    *,
    force_refresh: bool = False,
) -> Any:
    """Return a validated Groww SDK client, refreshing its daily token in memory."""
    _load_groww_environment()

    api_key = _groww_config_value(config, "GROWW_API_KEY", "api_key")
    api_secret = _groww_config_value(config, "GROWW_API_SECRET", "api_secret")
    access_token = _groww_config_value(config, "GROWW_ACCESS_TOKEN", "access_token")
    auth_mode = (
        os.getenv("GROWW_AUTH_MODE", "").strip()
        or _groww_config_value(config, "GROWW_AUTH_MODE", "auth_mode")
        or "api_key_secret"
    ).lower()

    with _GROWW_AUTH_LOCK:
        now = datetime.datetime.now(_IST)
        if (
            not force_refresh
            and _GROWW_CLIENT is not None
            and _GROWW_TOKEN_EXPIRES_AT is not None
            and now < _GROWW_TOKEN_EXPIRES_AT
        ):
            return _GROWW_CLIENT

        try:
            from growwapi import GrowwAPI
        except ImportError as exc:
            raise GrowwAuthConfigurationError(
                "The Groww SDK is missing. Install the project requirements (growwapi and pyotp)."
            ) from exc

        if access_token and not force_refresh:
            try:
                client = GrowwAPI(access_token)
                client.get_user_profile()
                return _cache_groww_client(client, access_token)
            except Exception as exc:
                if not _is_auth_error(exc):
                    raise
                if not (api_key and api_secret):
                    raise GrowwAuthConfigurationError(
                        "GROWW_ACCESS_TOKEN was rejected and no API credentials are configured "
                        "to generate a replacement."
                    ) from None

        if not api_key or not api_secret:
            raise GrowwAuthConfigurationError(
                "Set GROWW_API_KEY and GROWW_API_SECRET in ml-service/.env to generate a Groww access token."
            )
        if auth_mode not in {"api_key_secret", "totp"}:
            raise GrowwAuthConfigurationError(
                "GROWW_AUTH_MODE must be 'api_key_secret' or 'totp'; authentication modes are not guessed."
            )

        try:
            if auth_mode == "totp":
                try:
                    import pyotp
                except ImportError as exc:
                    raise GrowwAuthConfigurationError(
                        "TOTP mode requires pyotp. Install the project requirements."
                    ) from exc
                try:
                    totp = pyotp.TOTP(api_secret).now()
                except Exception:
                    raise GrowwAuthConfigurationError(
                        "Could not generate the Groww TOTP. Confirm GROWW_API_KEY is a Groww TOTP token "
                        "and GROWW_API_SECRET is its Base32 TOTP seed; API key/secret credentials "
                        "must use GROWW_AUTH_MODE=api_key_secret."
                    ) from None
                access_token = GrowwAPI.get_access_token(api_key=api_key, totp=totp)
            else:
                access_token = GrowwAPI.get_access_token(api_key=api_key, secret=api_secret)
            client = GrowwAPI(access_token)
            client.get_user_profile()
        except GrowwAuthConfigurationError:
            raise
        except Exception as exc:
            error_code = str(getattr(exc, "code", ""))
            if (_is_auth_error(exc) or error_code == "400") and auth_mode == "totp":
                raise GrowwAuthConfigurationError(
                    "Groww rejected TOTP authentication. Confirm GROWW_API_KEY is a Groww TOTP token "
                    "and GROWW_API_SECRET is its TOTP seed. Ordinary API key/secret credentials "
                    "require GROWW_AUTH_MODE=api_key_secret."
                ) from None
            if _is_auth_error(exc) or error_code == "400":
                raise GrowwAuthConfigurationError(
                    "Groww rejected API key/secret authentication. Confirm these are active Groww "
                    "Trading API credentials and that any required daily approval is complete."
                ) from None
            raise

        return _cache_groww_client(client, access_token)


def _run_sdk_request(
    client: Any,
    operation: Callable[[Any], Any],
    config: dict[str, Any] | None = None,
) -> Any:
    """Retry an SDK operation once after an authentication rejection."""
    try:
        return operation(client)
    except Exception as exc:
        if not _is_auth_error(exc):
            raise
        refreshed_client = get_groww_client(config, force_refresh=True)
        return operation(refreshed_client)


# ---------------------------------------------------------------------------
# Groww API constants
# ---------------------------------------------------------------------------

GROWW_BASE_URL      = "https://api.groww.in"
GROWW_API_VERSION   = "1.0"

# Groww segment / exchange names
SEGMENT_CASH  = "CASH"
SEGMENT_FNO   = "FNO"
EXCHANGE_NSE  = "NSE"
EXCHANGE_BSE  = "BSE"

# Interval map: Kite-style → Groww interval_in_minutes
_INTERVAL_MAP: dict[str, int] = {
    "minute":    1,
    "3minute":   3,
    "5minute":   5,
    "10minute":  10,
    "15minute":  15,
    "30minute":  30,
    "60minute":  60,
    "day":       1440,   # 24 * 60 — daily candles
    "week":      10080,
    "month":     43200,
}


# ─────────────────────────────────────────────────────────────────────────────
# Abstract Interface
# ─────────────────────────────────────────────────────────────────────────────

class GrowwInterface(ABC):
    """
    Abstract interface for all Groww API operations used by the trading bot.

    Method signatures are kept compatible with the old KiteInterface so that
    downstream code (agents.py, trading_bot.py, pcr_feed.py, etc.) doesn't
    need any changes.
    """

    # Exchange constants
    EXCHANGE_NSE = "NSE"
    EXCHANGE_NFO = "NFO"
    EXCHANGE_BSE = "BSE"

    # Transaction types
    TRANSACTION_TYPE_BUY  = "BUY"
    TRANSACTION_TYPE_SELL = "SELL"

    # Order types
    ORDER_TYPE_MARKET = "MARKET"
    ORDER_TYPE_LIMIT  = "LIMIT"
    ORDER_TYPE_SLM    = "SL-M"
    ORDER_TYPE_SL     = "SL"

    # Product types
    PRODUCT_MIS  = "MIS"
    PRODUCT_NRML = "NRML"
    PRODUCT_CNC  = "CNC"

    @abstractmethod
    def set_access_token(self, access_token: str) -> None:
        """Set the session access token."""
        ...

    @abstractmethod
    def login_url(self) -> str:
        """Return the Groww login / auth URL."""
        ...

    @abstractmethod
    def generate_session(self, request_token: str, api_secret: str) -> dict:
        """Exchange request_token for an access_token (paper mode returns a dummy)."""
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
# PaperGroww — Full Paper Trading Simulation
# ─────────────────────────────────────────────────────────────────────────────

class PaperGroww(GrowwInterface):
    """
    Complete paper trading implementation. No Groww account needed.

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
        self._orders: dict[str, dict] = {}   # order_id -> order_dict
        self._positions: list[dict] = []     # list of position dicts
        self._used_margin: float = 0.0
        # Instrument cache
        self._nse_instruments: list[dict] | None = None
        self._nfo_instruments: list[dict] | None = None

        logger.info(
            f"[PaperGroww] Initialized with ₹{initial_capital:,.0f} capital, "
            f"NIFTY base ≈ {underlying_base:,.0f}"
        )

    # ── Auth ──────────────────────────────────────────────────────────────

    def set_access_token(self, access_token: str) -> None:
        self._access_token = access_token
        logger.info("[PaperGroww] Access token set (paper mode — token is symbolic).")

    def login_url(self) -> str:
        return "https://groww.in/trade-api/login?mode=PAPER"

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
            "broker": "GROWW",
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
            reversion_speed = 0.001
            vol = 0.0002
            noise = random.gauss(0, 1) * vol * math.sqrt(dt)
            reversion = -reversion_speed * self._price_drift * dt
            self._price_drift += noise + reversion

        return round(self._base_price * (1 + self._price_drift), 2)

    def _option_premium(self, strike: float, opt_type: str, spot: float,
                        dte: int = 5) -> float:
        """Simplified Black-Scholes-ish premium estimate for simulation."""
        moneyness = (spot - strike) / spot
        if opt_type == "CE":
            intrinsic = max(0, spot - strike)
            if moneyness > 0.02:
                time_value = spot * 0.005 * math.sqrt(max(dte, 0.5))
            elif moneyness > -0.02:
                time_value = spot * 0.008 * math.sqrt(max(dte, 0.5))
            else:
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
                vix = 15.5 + random.uniform(-1.5, 1.5)
                result[key] = {"instrument_token": 264, "last_price": round(vix, 2)}
            elif "NFO:" in key:
                symbol = key.replace("NFO:", "")
                price = self._simulate_option_price(symbol, spot)
                result[key] = {"instrument_token": hash(key) & 0xFFFFFF, "last_price": price}
            else:
                result[key] = {"instrument_token": hash(key) & 0xFFFFFF, "last_price": spot}

        return result

    def _simulate_option_price(self, symbol: str, spot: float) -> float:
        """Extract strike and type from a NIFTY option symbol, return simulated premium."""
        try:
            if symbol.endswith("CE"):
                opt_type = "CE"
                strike_str = symbol[:-2]
            elif symbol.endswith("PE"):
                opt_type = "PE"
                strike_str = symbol[:-2]
            else:
                return 100.0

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
                    "low":  round(price * 0.995, 2),
                    "close": price,
                },
                "volume": random.randint(50000, 500000),
                "oi": random.randint(100000, 2000000),
                "depth": {
                    "buy":  [{"price": round(price - 0.05 * i, 2), "quantity": random.randint(100, 1000)} for i in range(5)],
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

        if interval == "day":
            delta = (to_date - from_date).days if hasattr(to_date, 'days') else 30
            num_bars = max(5, min(delta, 500))
            minutes_per_bar = 375
        elif interval == "15minute":
            num_bars = 25
            minutes_per_bar = 15
        else:
            num_bars = 75
            minutes_per_bar = 5

        price = spot * 0.998
        now = datetime.datetime.now()

        for i in range(num_bars):
            bar_time = now - datetime.timedelta(minutes=minutes_per_bar * (num_bars - i))
            change = random.gauss(0, 0.001) * price
            open_p  = round(price, 2)
            close_p = round(price + change, 2)
            high_p  = round(max(open_p, close_p) + abs(random.gauss(0, 0.0005) * price), 2)
            low_p   = round(min(open_p, close_p) - abs(random.gauss(0, 0.0005) * price), 2)
            volume  = random.randint(10000, 200000)

            bar = {
                "date": bar_time,
                "open": open_p,
                "high": high_p,
                "low":  low_p,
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
        """Build a realistic NIFTY NFO instrument list."""
        instruments = []
        spot = round(self._base_price / 50) * 50
        today = datetime.date.today()

        expiries = []
        d = today
        while len(expiries) < 4:
            d += datetime.timedelta(days=1)
            if d.weekday() == 3:  # Thursday
                expiries.append(d)

        token_counter = 10000

        for expiry in expiries:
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

            for offset in range(-10, 11):
                strike = spot + offset * 50
                for opt_type in ("CE", "PE"):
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

        logger.info(f"[PaperGroww] Built {len(instruments)} simulated NFO instruments.")
        return instruments

    # ── Orders ────────────────────────────────────────────────────────────

    def place_order(self, **params) -> str:
        """Simulate order placement with instant fill for MARKET, near-instant for LIMIT."""
        order_id = f"paper_{uuid.uuid4().hex[:12]}"
        symbol     = params.get("tradingsymbol", "UNKNOWN")
        qty        = int(params.get("quantity", 0))
        txn_type   = params.get("transaction_type", "BUY")
        order_type = params.get("order_type", "MARKET")
        price      = float(params.get("price", 0) or 0)
        trigger    = float(params.get("trigger_price", 0) or 0)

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

        if status == "COMPLETE":
            self._update_position(order)

        logger.info(
            f"[PaperGroww] Order {order_id}: {txn_type} {qty}x {symbol} "
            f"@ ₹{fill_price:.2f} [{status}]"
        )
        return order_id

    def modify_order(self, variety: str, order_id: str, **params) -> str:
        if order_id in self._orders:
            order = self._orders[order_id]
            for key, val in params.items():
                if key in order:
                    order[key] = val
            logger.info(f"[PaperGroww] Modified order {order_id}: {params}")
        return order_id

    def cancel_order(self, variety: str, order_id: str) -> str:
        if order_id in self._orders:
            self._orders[order_id]["status"] = "CANCELLED"
            logger.info(f"[PaperGroww] Cancelled order {order_id}")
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
        symbol   = order["tradingsymbol"]
        qty      = order["filled_quantity"]
        price    = order["average_price"]
        txn_type = order["transaction_type"]

        existing = None
        for pos in self._positions:
            if pos["tradingsymbol"] == symbol:
                existing = pos
                break

        if existing:
            if txn_type == "BUY":
                existing["quantity"]     += qty
                existing["buy_quantity"] += qty
                existing["buy_price"]     = price
            else:
                existing["quantity"]      -= qty
                existing["sell_quantity"] += qty
                existing["sell_price"]     = price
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
                "buy_quantity":  qty if txn_type == "BUY"  else 0,
                "sell_quantity": qty if txn_type == "SELL" else 0,
                "buy_price":  price if txn_type == "BUY"  else 0,
                "sell_price": price if txn_type == "SELL" else 0,
            })
            if txn_type == "BUY":
                self._used_margin += price * qty

    def positions(self) -> dict:
        spot = self._current_nifty_price()
        for pos in self._positions:
            symbol = pos["tradingsymbol"]
            pos["last_price"] = self._simulate_option_price(symbol, spot)
            if pos["quantity"] > 0:
                pos["pnl"] = round((pos["last_price"] - pos["average_price"]) * pos["quantity"], 2)
            elif pos["quantity"] < 0:
                pos["pnl"] = round((pos["average_price"] - pos["last_price"]) * abs(pos["quantity"]), 2)
            else:
                if pos["buy_quantity"] > 0:
                    pos["pnl"] = round(
                        (pos["sell_price"] - pos["buy_price"]) * pos["buy_quantity"], 2
                    )

        return {
            "net": [p for p in self._positions if p["quantity"] != 0],
            "day": self._positions,
        }


# ─────────────────────────────────────────────────────────────────────────────
# LiveGroww — Thin Wrapper Around Real Groww Trade API
# ─────────────────────────────────────────────────────────────────────────────

class LiveGroww(GrowwInterface):
    """
    Read-only wrapper around the Groww market-data REST API.

    Usage:
        groww = LiveGroww(api_key="your_groww_api_key")
        # Then pass `groww` to TradingBotOrchestrator just like the old kite object.

    Endpoints used:
        GET  /v1/live-data/quote          — LTP and quote (OHLC, OI, depth)
        GET  /v1/historical/candle/range  — Historical OHLCV
        GET  /v1/instruments              — Instrument list
        GET  /v1/user/profile             — Profile
    """

    def __init__(
        self,
        api_key: str = "",
        api_secret: str = "",
        timeout: int = 30,
        access_token: str | None = None,
        auth_mode: str = "api_key_secret",
    ):
        self._api_key = api_key.strip()
        self._api_secret = api_secret.strip()
        self._auth_mode = auth_mode.strip().lower() or "api_key_secret"
        self._access_token: str | None = None
        self._timeout = timeout
        self._instruments_by_token: dict[int, dict] = {}
        self._session = requests.Session()
        self._session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-API-VERSION": GROWW_API_VERSION,
        })
        if access_token:
            self.set_access_token(access_token)
        logger.info("[LiveGroww] Initialized Groww Trade API client.")

    # ── Auth ──────────────────────────────────────────────────────────────

    def set_access_token(self, access_token: str) -> None:
        access_token = access_token.strip()
        if not access_token:
            raise TokenException("[LiveGroww] Access token cannot be empty.")
        self._access_token = access_token
        self._session.headers.update({
            "Authorization": f"Bearer {self._access_token}",
        })
        logger.info("[LiveGroww] Access token set.")

    def generate_access_token(self) -> str:
        """Generate a fresh SDK token and retain it only in process memory."""
        auth_config = {
            "groww": {
                "api_key": self._api_key,
                "api_secret": self._api_secret,
                "auth_mode": self._auth_mode,
            }
        }
        get_groww_client(auth_config, force_refresh=True)
        if not _GROWW_ACCESS_TOKEN:
            raise TokenException("[LiveGroww] Groww SDK did not return an access token.")
        self.set_access_token(_GROWW_ACCESS_TOKEN)
        return _GROWW_ACCESS_TOKEN

    def login_url(self) -> str:
        return "https://groww.in/trade-api"

    def generate_session(self, request_token: str, api_secret: str) -> dict:
        """Backward-compatible method that generates a session through the SDK."""
        if api_secret:
            self._api_secret = api_secret
        token = self.generate_access_token()
        return {"access_token": token, "api_key": self._api_key}

    # ── Internals ─────────────────────────────────────────────────────────

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | None = None,
    ) -> dict:
        normalized_path = path.split("?", 1)[0].rstrip("/")
        if method.upper() != "GET" or normalized_path not in {
            "/v1/user/detail",
            "/v1/live-data/quote",
            "/v1/historical/candle/range",
        }:
            if "/order/" in normalized_path or normalized_path.endswith("/order"):
                guard_no_live_order(f"{method.upper()} {normalized_path}")
            raise GrowwMarketDataOnlyError(
                f"Groww endpoint {normalized_path!r} is not permitted in market-data-only mode."
            )
        if not self._access_token:
            raise TokenException(
                "[LiveGroww] No access token is available; configure Groww API credentials for automatic refresh."
            )
        url = f"{GROWW_BASE_URL}{path}"
        try:
            for attempt in range(2):
                request_kwargs: dict[str, Any] = {"timeout": self._timeout}
                if params is not None:
                    request_kwargs["params"] = params
                if json_body is not None:
                    request_kwargs["json"] = json_body
                resp = getattr(self._session, method.lower())(url, **request_kwargs)
                if resp.status_code == 401:
                    if attempt:
                        raise TokenException(f"Groww API: Unauthorized (401). URL={url}")
                    refresh_config = {
                        "groww": {
                            "api_key": self._api_key,
                            "api_secret": self._api_secret,
                            "auth_mode": self._auth_mode,
                        }
                    }
                    try:
                        get_groww_client(refresh_config, force_refresh=True)
                    except GrowwAuthConfigurationError as exc:
                        raise TokenException(str(exc)) from None
                    except Exception:
                        raise TokenException(
                            "Groww rejected the access token and automatic refresh failed. "
                            "Verify credential type, auth mode, and daily approval."
                        ) from None
                    if not _GROWW_ACCESS_TOKEN:
                        raise TokenException("Groww token refresh returned no access token.")
                    self.set_access_token(_GROWW_ACCESS_TOKEN)
                    continue
                if resp.status_code == 403:
                    raise PermissionException(f"Groww API: Forbidden (403). URL={url}")
                if resp.status_code == 400:
                    raise InputException(f"Groww API: Bad request (400). URL={url} Body={resp.text[:200]}")
                resp.raise_for_status()
                data = resp.json()
                if data.get("status") not in ("SUCCESS", None) and "payload" not in data and "data" not in data:
                    raise DataException(
                        f"Groww API error: {data.get('errorCode', 'UNKNOWN')} — {data.get('message', '')}"
                    )
                return data
            raise TokenException(f"Groww API: Unauthorized (401). URL={url}")
        except requests.exceptions.Timeout:
            raise NetworkException(f"Groww API timeout: {url}")
        except requests.exceptions.ConnectionError as e:
            raise NetworkException(f"Groww API connection error: {e}")

    def _get(self, path: str, params: dict | None = None) -> dict:
        return self._request("GET", path, params=params)

    def _post(self, path: str, json_body: dict) -> dict:
        return self._request("POST", path, json_body=json_body)

    def _put(self, path: str, json_body: dict) -> dict:
        return self._request("PUT", path, json_body=json_body)

    def _delete(self, path: str) -> dict:
        return self._request("DELETE", path)

    # ── Symbol helpers ────────────────────────────────────────────────────

    @staticmethod
    def _parse_instrument_key(key: str) -> tuple[str, str, str]:
        """
        Parse 'NSE:NIFTY 50' → (exchange='NSE', segment='CASH', symbol='NIFTY 50')
        Parse 'NFO:NIFTY25JAN24500CE' → (exchange='NSE', segment='FNO', symbol=...)
        """
        if ":" in key:
            exch, sym = key.split(":", 1)
        else:
            exch, sym = "NSE", key

        exch = exch.strip().upper()
        sym = sym.strip()
        if not exch or not sym:
            raise InputException(f"Invalid Groww instrument key: {key!r}")
        if exch == "NFO":
            return "NSE", SEGMENT_FNO, sym
        return exch, SEGMENT_CASH, sym

    def _parse_market_data_key(self, key: str) -> tuple[str, str, str]:
        if key.isdigit():
            instrument = self._instruments_by_token.get(int(key))
            if instrument is None:
                raise InputException(
                    f"Unknown Groww instrument token {key!r}; load the instrument list "
                    "or pass an exchange:symbol key."
                )
            instrument_exchange = str(instrument.get("exchange") or "").upper()
            instrument_segment = str(instrument.get("segment") or "").upper()
            if instrument_exchange == "NFO" or "FNO" in instrument_segment or "NFO-" in instrument_segment:
                return "NSE", SEGMENT_FNO, instrument["tradingsymbol"]
            return instrument_exchange, SEGMENT_CASH, instrument["tradingsymbol"]
        return self._parse_instrument_key(key)

    @staticmethod
    def _market_payload(data: dict) -> dict:
        payload = data.get("payload")
        if payload is None:
            payload = data.get("data")
        if not isinstance(payload, dict):
            raise DataException("Groww quote response is missing its payload.")
        return payload

    @staticmethod
    def _required_quote_number(payload: dict, keys: tuple[str, ...], field: str) -> float:
        value = next((payload[key] for key in keys if payload.get(key) is not None), None)
        if value is None:
            raise DataException(f"Groww quote response is missing {field}.")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise DataException(f"Groww quote response has invalid {field}.") from exc
        if not math.isfinite(number):
            raise DataException(f"Groww quote response has invalid {field}.")
        return number

    @staticmethod
    def _quote_instrument_token(payload: dict) -> int:
        value = payload.get("instrumentToken") or payload.get("exchangeToken") or 0
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise DataException("Groww quote response has an invalid instrument token.") from exc

    # ── Profile ───────────────────────────────────────────────────────────

    def profile(self) -> dict:
        data = self._get("/v1/user/detail")
        payload = data.get("payload") or data.get("data") or {}
        return {
            "user_id":   payload.get("clientId") or payload.get("vendorUserId") or "",
            "user_name": payload.get("name") or payload.get("displayName") or "",
            "email":     payload.get("email") or "",
            "broker":    "GROWW",
        }

    # ── Margins ───────────────────────────────────────────────────────────

    def margins(self) -> dict:
        raise GrowwMarketDataOnlyError(
            "Groww account margins are disabled; Groww is configured as a market-data source only."
        )

    # ── LTP / Quote ───────────────────────────────────────────────────────

    def ltp(self, instruments: str | list[str]) -> dict:
        """
        Fetch LTP from Groww API.
        instruments: "NSE:NIFTY 50" or ["NSE:NIFTY 50", "NFO:NIFTY25JAN24500CE"]
        Returns: {"NSE:NIFTY 50": {"last_price": 24500.0, ...}, ...}

        Groww endpoint: GET /v1/live-data/quote
        """
        if isinstance(instruments, str):
            instruments = [instruments]

        result = {}
        for key in instruments:
            exch, segment, symbol = self._parse_market_data_key(key)
            data = self._get("/v1/live-data/quote", params={
                "exchange": exch,
                "segment": segment,
                "trading_symbol": symbol,
            })
            payload = self._market_payload(data)
            ltp_val = self._required_quote_number(
                payload, ("ltp", "lastTradedPrice", "lastPrice"), "LTP"
            )
            result[key] = {
                "instrument_token": self._quote_instrument_token(payload),
                "last_price": ltp_val,
            }

        return result

    def quote(self, instruments: str | list[str]) -> dict:
        """Fetch a live quote with actual LTP and OHLC values from Groww."""
        if isinstance(instruments, str):
            instruments = [instruments]

        result = {}
        for key in instruments:
            exch, segment, symbol = self._parse_market_data_key(key)
            data = self._get("/v1/live-data/quote", params={
                "exchange": exch,
                "segment": segment,
                "trading_symbol": symbol,
            })
            payload = self._market_payload(data)
            ltp_val = self._required_quote_number(
                payload, ("ltp", "lastTradedPrice", "lastPrice"), "LTP"
            )
            ohlc = payload.get("ohlc")
            if not isinstance(ohlc, dict):
                raise DataException("Groww quote response is missing OHLC data.")
            quote_ohlc = {
                field: self._required_quote_number(ohlc, (field,), field)
                for field in ("open", "high", "low", "close")
            }
            result[key] = {
                "instrument_token": self._quote_instrument_token(payload),
                "last_price": ltp_val,
                "ohlc": quote_ohlc,
                "volume": int(payload.get("volume") or payload.get("tradedVolume") or 0),
                "oi": int(payload.get("oi") or payload.get("openInterest") or 0),
                "depth": payload.get("depth") or {},
            }

        return result

    # ── Historical Data ───────────────────────────────────────────────────

    def historical_data(
        self, instrument_token: int, from_date, to_date,
        interval: str = "5minute", continuous: bool = False, oi: bool = False,
        exchange: str = "NSE", segment: str = SEGMENT_CASH,
        trading_symbol: str = "NIFTY 50",
    ) -> list[dict]:
        """
        Fetch historical OHLCV from Groww.

        Groww endpoint: GET /v1/historical/candle/range
        Required params: exchange, segment, trading_symbol, start_time, end_time,
                         interval_in_minutes

        Note: The `instrument_token` parameter is kept for API compatibility but
        Groww uses symbol names instead. The caller (agents.py) passes a token
        but we use the stored symbol mapping where possible. For full accuracy,
        use the exchange/segment/trading_symbol overrides.
        """
        interval_minutes = _INTERVAL_MAP.get(interval, 5)
        instrument = self._instruments_by_token.get(int(instrument_token))
        if instrument is not None:
            instrument_exchange = str(instrument.get("exchange") or "").upper()
            instrument_segment = str(instrument.get("segment") or "").upper()
            if instrument_exchange == "NFO" or "FNO" in instrument_segment or "NFO-" in instrument_segment:
                exchange, segment = "NSE", SEGMENT_FNO
            else:
                exchange, segment = instrument_exchange, SEGMENT_CASH
            trading_symbol = instrument["tradingsymbol"]
        elif (
            exchange == "NSE"
            and segment == SEGMENT_CASH
            and trading_symbol == "NIFTY 50"
        ):
            raise InputException(
                f"Unknown Groww instrument token {instrument_token}; load the instrument list "
                "before requesting historical data."
            )

        # Normalise dates to datetime
        if isinstance(from_date, datetime.date) and not isinstance(from_date, datetime.datetime):
            from_dt = datetime.datetime.combine(from_date, datetime.time(9, 15))
        else:
            from_dt = from_date

        if isinstance(to_date, datetime.date) and not isinstance(to_date, datetime.datetime):
            to_dt = datetime.datetime.combine(to_date, datetime.time(15, 30))
        else:
            to_dt = to_date

        start_str = from_dt.strftime("%Y-%m-%d %H:%M:%S")
        end_str   = to_dt.strftime("%Y-%m-%d %H:%M:%S")

        try:
            data = self._get("/v1/historical/candle/range", params={
                "exchange":           exchange,
                "segment":            segment,
                "trading_symbol":     trading_symbol,
                "start_time":         start_str,
                "end_time":           end_str,
                "interval_in_minutes": interval_minutes,
            })
            payload  = data.get("payload") or data.get("data") or {}
            candles  = payload.get("candles") or []

            bars = []
            for c in candles:
                # Groww candle format: [epoch_seconds, open, high, low, close, volume]
                if len(c) < 6:
                    continue
                epoch, o, h, l, cl, vol = c[0], c[1], c[2], c[3], c[4], c[5]
                bar = {
                    "date":   datetime.datetime.fromtimestamp(epoch),
                    "open":   float(o),
                    "high":   float(h),
                    "low":    float(l),
                    "close":  float(cl),
                    "volume": int(vol),
                }
                if oi and len(c) >= 7:
                    bar["oi"] = int(c[6])
                bars.append(bar)

            return bars
        except Exception as e:
            logger.warning(f"[LiveGroww] historical_data({trading_symbol}, {interval}) failed: {e}")
            return []

    # ── Instruments ───────────────────────────────────────────────────────

    def instruments(self, exchange: str) -> list[dict]:
        """
        Download the full instrument master from Groww.
        Groww provides a CSV master file at:
          https://growwapi-assets.groww.in/instruments/instrument.csv
        Returns list of dicts with fields matching the old Kite format for
        downstream compatibility.
        """
        import io
        import csv

        INSTRUMENT_CSV_URL = "https://growwapi-assets.groww.in/instruments/instrument.csv"

        try:
            # Instruments CSV is publicly accessible — no auth needed
            resp = self._session.get(INSTRUMENT_CSV_URL, timeout=self._timeout)
            resp.raise_for_status()
            reader = csv.DictReader(io.StringIO(resp.text))

            instruments = []
            for row in reader:
                # Filter by exchange
                row_exchange = str(row.get("exchange") or row.get("Exchange") or "").upper()
                row_segment  = str(row.get("segment") or row.get("Segment") or "").upper()

                # Map exchange filter: NFO = NSE F&O, NSE = NSE Cash
                if exchange == "NFO" and ("FNO" not in row_segment and "F&O" not in row_segment and "FUT" not in str(row.get("instrumentType","")).upper() and "OPT" not in str(row.get("instrumentType","")).upper()):
                    continue
                if exchange == "NSE" and row_exchange != "NSE":
                    continue
                if exchange == "BSE" and row_exchange != "BSE":
                    continue

                expiry_raw = row.get("expiry") or row.get("Expiry") or row.get("expiryDate") or ""
                expiry = None
                if expiry_raw and expiry_raw.strip():
                    try:
                        expiry = datetime.datetime.strptime(expiry_raw.strip()[:10], "%Y-%m-%d").date()
                    except Exception:
                        pass

                instrument = {
                    "instrument_token": int(
                        row.get("instrumentToken")
                        or row.get("instrument_token")
                        or row.get("token")
                        or row.get("Token")
                        or 0
                    ),
                    "exchange_token":   int(row.get("exchangeToken") or 0),
                    "tradingsymbol":    str(
                        row.get("tradingSymbol")
                        or row.get("trading_symbol")
                        or row.get("symbol")
                        or row.get("Symbol")
                        or ""
                    ),
                    "name":             str(row.get("name") or row.get("Name") or row.get("underlying") or ""),
                    "exchange":         exchange,
                    "segment":          row_segment,
                    "instrument_type":  str(row.get("instrumentType") or row.get("optionType") or "EQ"),
                    "lot_size":         int(float(row.get("lotSize") or row.get("lotsize") or 1)),
                    "tick_size":        float(row.get("tickSize") or row.get("ticksize") or 0.05),
                    "expiry":           expiry,
                    "strike":           float(row.get("strikePrice") or row.get("strike") or 0),
                }
                instruments.append(instrument)
                if instrument["instrument_token"]:
                    self._instruments_by_token[instrument["instrument_token"]] = instrument
            logger.info(f"[LiveGroww] Loaded {len(instruments)} instruments for {exchange} from CSV.")
            return instruments
        except Exception as e:
            logger.warning(f"[LiveGroww] instruments({exchange}) CSV download failed: {e}")
            return []

    # ── Explicitly disabled account/order operations ───────────────────────

    def place_order(self, **params) -> str:
        guard_no_live_order("place_order")

    def modify_order(self, variety: str, order_id: str, **params) -> str:
        guard_no_live_order("modify_order")

    def cancel_order(self, variety: str, order_id: str) -> str:
        guard_no_live_order("cancel_order")

    def orders(self) -> list[dict]:
        raise GrowwMarketDataOnlyError(
            "Groww order-book access is disabled; only market data may be read."
        )

    def order_history(self, order_id: str) -> list[dict]:
        raise GrowwMarketDataOnlyError(
            "Groww order-history access is disabled; only market data may be read."
        )

    def positions(self) -> dict:
        raise GrowwMarketDataOnlyError(
            "Groww positions are disabled; paper positions belong to the virtual broker."
        )


class ResolvedFnoSymbol(NamedTuple):
    """Order/quote trading symbol plus Groww symbol accepted by candle history."""

    trading_symbol: str
    groww_symbol: str


def _instrument_records(instruments: Any) -> list[dict[str, Any]]:
    if hasattr(instruments, "to_dict"):
        records = instruments.to_dict(orient="records")
    else:
        records = instruments
    if not isinstance(records, (list, tuple)):
        raise DataException("Groww SDK returned an unsupported instruments format.")
    return [dict(record) for record in records if isinstance(record, dict)]


def _instrument_expiry(instrument: dict[str, Any]) -> datetime.date | None:
    value = instrument.get("expiry_date") or instrument.get("expiry")
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _load_groww_instruments(
    client: Any,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Load and cache Groww's full instrument master for the current IST day."""
    global _GROWW_INSTRUMENTS_DATE, _GROWW_INSTRUMENTS
    today = datetime.datetime.now(_IST).date()
    with _GROWW_INSTRUMENTS_LOCK:
        if _GROWW_INSTRUMENTS_DATE == today and _GROWW_INSTRUMENTS:
            return _GROWW_INSTRUMENTS

        records = _instrument_records(
            _run_sdk_request(client, lambda sdk: sdk.get_all_instruments(), config)
        )
        if not records:
            raise DataException("Groww's instrument master is empty.")
        _GROWW_INSTRUMENTS = records
        _GROWW_INSTRUMENTS_DATE = today
        return _GROWW_INSTRUMENTS


def _load_fno_instruments(client: Any, config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    global _FNO_INSTRUMENTS_DATE, _FNO_INSTRUMENTS
    today = datetime.datetime.now(_IST).date()
    if _FNO_INSTRUMENTS_DATE == today and _FNO_INSTRUMENTS:
        return _FNO_INSTRUMENTS

    _FNO_INSTRUMENTS = [
        row for row in _load_groww_instruments(client, config)
        if str(row.get("segment") or "").upper() == "FNO"
    ]
    if not _FNO_INSTRUMENTS:
        raise DataException("Groww's instrument master contains no FNO contracts.")
    _FNO_INSTRUMENTS_DATE = today
    return _FNO_INSTRUMENTS


def _get_underlying_ltp(client: Any, underlying: str, config: dict[str, Any] | None) -> float:
    exchange_symbol = f"NSE_{underlying}"
    result = _run_sdk_request(
        client,
        lambda sdk: sdk.get_ltp(
            segment=getattr(sdk, "SEGMENT_CASH", "CASH"),
            exchange_trading_symbols=exchange_symbol,
        ),
        config,
    )
    value = result.get(exchange_symbol) if isinstance(result, dict) else None
    if isinstance(value, dict):
        value = value.get("ltp") or value.get("last_price")
    if value is None and isinstance(result, dict):
        value = result.get("ltp") or result.get("last_price")
    try:
        ltp = float(value)
    except (TypeError, ValueError) as exc:
        raise DataException(
            f"Groww returned no usable spot LTP for {underlying}; set a numeric FNO strike in config.yaml."
        ) from exc
    if not math.isfinite(ltp) or ltp <= 0:
        raise DataException(f"Groww returned an invalid spot LTP for {underlying}.")
    return ltp


def resolve_fno_symbol(
    groww: Any,
    config: dict[str, Any] | None = None,
    symbol: str | None = None,
) -> ResolvedFnoSymbol:
    """Resolve a configured FNO underlying or contract using Groww's instrument master."""
    _load_groww_environment()
    groww_config = (config or {}).get("groww") or {}
    contract_config = groww_config.get("fno_contract") or {}
    requested = (
        symbol
        or os.getenv("GROWW_FNO_SYMBOL", "").strip()
        or str(contract_config.get("underlying") or "").strip()
    )
    if not requested:
        raise InputException(
            "Set GROWW_FNO_SYMBOL to a full Groww FNO symbol or underlying, "
            "or configure groww.fno_contract.underlying in config.yaml."
        )

    instruments = _load_fno_instruments(groww, config)
    requested_upper = requested.upper()
    exact = [
        row for row in instruments
        if requested_upper in {
            str(row.get("trading_symbol") or "").upper(),
            str(row.get("groww_symbol") or "").upper(),
        }
    ]
    if exact:
        contract = exact[0]
        trading_symbol = str(contract.get("trading_symbol") or "").strip()
        groww_symbol = str(contract.get("groww_symbol") or "").strip()
        if not trading_symbol or not groww_symbol:
            raise DataException(f"Groww instrument record for {requested!r} is missing a symbol field.")
        return ResolvedFnoSymbol(trading_symbol, groww_symbol)

    underlying = requested_upper
    underlying_contracts = [
        row for row in instruments
        if str(row.get("underlying_symbol") or "").upper() == underlying
    ]
    if not underlying_contracts:
        if any(character.isdigit() or character in "-_" for character in requested):
            raise InputException(f"Groww FNO contract {requested!r} was not found in the instrument master.")
        raise InputException(f"Groww FNO instrument master has no contracts for underlying {requested!r}.")

    contract_type = str(
        contract_config.get("type") or contract_config.get("instrument_type") or "option"
    ).strip().lower()
    option_type = "CE"
    if contract_type in {"future", "futures", "fut"}:
        candidates = [
            row for row in underlying_contracts
            if str(row.get("instrument_type") or "").upper() == "FUT"
        ]
    elif contract_type in {"option", "options", "opt"}:
        option_type = str(contract_config.get("option_type") or "CE").strip().upper()
        if option_type not in {"CE", "PE"}:
            raise InputException("groww.fno_contract.option_type must be CE or PE.")
        candidates = [
            row for row in underlying_contracts
            if str(row.get("instrument_type") or "").upper() == option_type
        ]
    else:
        raise InputException("groww.fno_contract.type must be 'option' or 'future'.")

    today = datetime.datetime.now(_IST).date()
    candidates = [
        row for row in candidates
        if (expiry := _instrument_expiry(row)) is not None and expiry >= today
    ]
    if not candidates:
        raise InputException(
            f"No valid {contract_type} contracts remain for {underlying} after filtering expired instruments."
        )

    is_option = contract_type in {"option", "options", "opt"}
    strike: float | None = None
    if is_option:
        configured_strike = contract_config.get("strike", "ATM")
        if configured_strike is not None and str(configured_strike).strip().upper() != "ATM":
            try:
                strike = float(configured_strike)
            except (TypeError, ValueError) as exc:
                raise InputException("groww.fno_contract.strike must be 'ATM' or a numeric strike.") from exc
            candidates = [
                row for row in candidates
                if (listed_strike := _finite_number(row.get("strike_price"))) is not None
                and math.isclose(listed_strike, strike, abs_tol=1e-8)
            ]
            if not candidates:
                raise InputException(
                    f"No {option_type} contract for {underlying} at strike {strike:g}."
                )

    nearest_expiry = min(_instrument_expiry(row) for row in candidates)
    candidates = [row for row in candidates if _instrument_expiry(row) == nearest_expiry]

    if is_option:
        if strike is None:
            spot = _get_underlying_ltp(groww, underlying, config)
            candidates = [
                row for row in candidates
                if _finite_number(row.get("strike_price")) is not None
            ]
            if not candidates:
                raise InputException(f"No strikes are listed for {underlying} expiry {nearest_expiry}.")
            contract = min(
                candidates,
                key=lambda row: abs(float(row["strike_price"]) - spot),
            )
        else:
            contract = candidates[0]
    else:
        contract = candidates[0]

    trading_symbol = str(contract.get("trading_symbol") or "").strip()
    groww_symbol = str(contract.get("groww_symbol") or "").strip()
    if not trading_symbol or not groww_symbol:
        raise DataException(f"Groww instrument record for {underlying!r} is missing a symbol field.")
    return ResolvedFnoSymbol(trading_symbol, groww_symbol)


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# ─────────────────────────────────────────────────────────────────────────────
# Factory — Picks the right implementation based on config
# ─────────────────────────────────────────────────────────────────────────────

_ACTIVE_GROWW: GrowwInterface | None = None


def get_active_groww() -> GrowwInterface | None:
    """Return the active Groww client created by create_groww."""
    return _ACTIVE_GROWW


def create_groww(config: dict) -> GrowwInterface:
    """
    Factory function that creates the appropriate Groww implementation.

    - trading_flags.paper_trading=true → PaperGroww, regardless of credentials
    - trading_flags.paper_trading=false → validated LiveGroww

    Access tokens are generated and cached in process memory, never persisted.
    """
    global _ACTIVE_GROWW
    paper_trading = bool((config.get("trading_flags") or {}).get("paper_trading", True))

    if paper_trading:
        initial_capital = 15000.0
        tiers = config.get("risk_tiers", [])
        if tiers:
            first_max = tiers[0].get("max_capital")
            if first_max and isinstance(first_max, (int, float)):
                initial_capital = min(first_max, 15000.0)
        logger.info(
            "[GrowwFactory] paper_trading is enabled; using PaperGroww "
            f"(₹{initial_capital:,.0f} simulated capital)."
        )
        groww = PaperGroww(initial_capital=initial_capital)
        _ACTIVE_GROWW = groww
        return groww

    _load_groww_environment()
    api_key = _groww_config_value(config, "GROWW_API_KEY", "api_key")
    api_secret = _groww_config_value(config, "GROWW_API_SECRET", "api_secret")
    access_token = _groww_config_value(config, "GROWW_ACCESS_TOKEN", "access_token")
    auth_mode = (
        os.getenv("GROWW_AUTH_MODE", "").strip()
        or _groww_config_value(config, "GROWW_AUTH_MODE", "auth_mode")
        or "api_key_secret"
    )

    if api_key or api_secret or access_token:
        logger.info("[GrowwFactory] Groww credentials detected; validating a live SDK session.")
        get_groww_client(config)
        if not _GROWW_ACCESS_TOKEN:
            raise GrowwAuthConfigurationError("Groww client initialization completed without an access token.")
        groww = LiveGroww(
            api_key=api_key,
            api_secret=api_secret,
            access_token=_GROWW_ACCESS_TOKEN,
            auth_mode=auth_mode,
        )
        _ACTIVE_GROWW = groww
        return groww

    raise GrowwAuthConfigurationError(
        "trading_flags.paper_trading is false, but Groww credentials are missing. "
        "Set GROWW_API_KEY and GROWW_API_SECRET or a valid GROWW_ACCESS_TOKEN."
    )


def get_active_kite() -> GrowwInterface | None:
    """Backward-compatible alias for get_active_groww."""
    return get_active_groww()


def create_kite(config: dict) -> GrowwInterface:
    """Backward-compatible alias for create_groww."""
    return create_groww(config)
