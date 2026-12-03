"""Read-only Groww market data helpers and polling/replay feed."""

from __future__ import annotations

import asyncio
import datetime
import logging
import math
import threading
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable

from groww_interface import (
    DataException,
    InputException,
    _instrument_expiry,
    _instrument_records,
    _load_fno_instruments,
    _load_groww_instruments,
    _run_sdk_request,
    get_groww_client,
    resolve_fno_symbol,
)

logger = logging.getLogger(__name__)

_IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30), name="IST")
_INTERVAL_ALIASES = {
    "1m": "1minute",
    "1minute": "1minute",
    "3m": "3minute",
    "3minute": "3minute",
    "5m": "5minute",
    "5minute": "5minute",
    "10m": "10minute",
    "10minute": "10minute",
    "15m": "15minute",
    "15minute": "15minute",
    "30m": "30minute",
    "30minute": "30minute",
    "1h": "1hour",
    "60minute": "1hour",
    "day": "1day",
    "1day": "1day",
    "week": "1week",
    "month": "1month",
}
_SPOT_SYMBOLS = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "FINNIFTY": "NIFTY FIN SERVICE",
    "SENSEX": "SENSEX",
}


def _unwrap_response(response: Any) -> Any:
    if isinstance(response, dict):
        for key in ("payload", "data"):
            value = response.get(key)
            if isinstance(value, (dict, list)):
                return value
    return response


def _as_finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise DataException(f"Groww returned invalid {label}.") from exc
    if not math.isfinite(result):
        raise DataException(f"Groww returned invalid {label}.")
    return result


def _parse_market_key(symbol: str) -> tuple[str, str, str]:
    if not isinstance(symbol, str) or not symbol.strip():
        raise InputException("A non-empty Groww symbol is required.")
    value = symbol.strip()
    exchange, trading_symbol = value.split(":", 1) if ":" in value else ("NSE", value)
    exchange = exchange.strip().upper()
    trading_symbol = trading_symbol.strip()
    if not trading_symbol:
        raise InputException("A non-empty Groww trading symbol is required.")
    if exchange == "NFO":
        return "NSE", "FNO", trading_symbol
    if exchange not in {"NSE", "BSE"}:
        raise InputException(f"Unsupported Groww exchange {exchange!r}.")
    return exchange, "CASH", trading_symbol


def _sdk_exchange_symbol(exchange: str, trading_symbol: str) -> str:
    return f"{exchange}_{trading_symbol}"


def _market_record(payload: Any, sdk_key: str) -> dict[str, Any]:
    payload = _unwrap_response(payload)
    if isinstance(payload, dict):
        record = payload.get(sdk_key)
        if record is None and len(payload) == 1:
            record = next(iter(payload.values()))
        if record is None and any(key in payload for key in ("ltp", "last_price", "ohlc")):
            record = payload
        if isinstance(record, dict):
            return record
        if record is not None:
            return {"ltp": record}
    raise DataException(f"Groww returned no quote data for {sdk_key}.")


def _timestamp(value: Any) -> datetime.datetime | None:
    if isinstance(value, datetime.datetime):
        parsed = value
    elif isinstance(value, (int, float)):
        epoch = float(value)
        if epoch > 10_000_000_000:
            epoch /= 1000
        parsed = datetime.datetime.fromtimestamp(epoch, tz=_IST)
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=_IST)
    return parsed.astimezone(_IST)


def _candle_date(value: Any) -> datetime.datetime | None:
    parsed = _timestamp(value)
    if parsed is not None:
        return parsed
    if isinstance(value, str):
        for date_format in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.datetime.strptime(value, date_format).replace(tzinfo=_IST)
            except ValueError:
                continue
    return None


def _normalize_candles(response: Any) -> list[dict[str, Any]]:
    payload = _unwrap_response(response)
    if isinstance(payload, dict):
        rows = payload.get("candles") or payload.get("items") or []
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []

    candles: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict):
            timestamp = _candle_date(
                row.get("timestamp") or row.get("date") or row.get("time")
            )
            values = (
                row.get("open"),
                row.get("high"),
                row.get("low"),
                row.get("close"),
                row.get("volume", 0),
            )
        elif isinstance(row, (list, tuple)) and len(row) >= 6:
            timestamp = _candle_date(row[0])
            values = tuple(row[1:6])
        else:
            continue
        if timestamp is None:
            continue
        try:
            open_price, high, low, close, volume = (
                _as_finite_float(value, "candle value") for value in values
            )
        except DataException:
            continue
        candles.append({
            "date": timestamp,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })
    return sorted(candles, key=lambda candle: candle["date"])


class _RequestRateLimiter:
    def __init__(self, min_interval_seconds: float):
        self._min_interval = max(0.0, min_interval_seconds)
        self._lock = threading.Lock()
        self._last_request = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._min_interval - (now - self._last_request)
            if delay > 0:
                time.sleep(delay)
            self._last_request = time.monotonic()


class GrowwMarketDataClient:
    """Typed convenience API over Groww's authenticated, read-only SDK methods."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        sdk_client: Any | None = None,
        request_rate_per_second: float | None = None,
        batch_size: int | None = None,
    ):
        self.config = config or {}
        self._sdk_client = sdk_client
        market_config = self.config.get("market_data") or {}
        rate = (
            float(market_config.get("request_rate_per_second", 5))
            if request_rate_per_second is None
            else request_rate_per_second
        )
        self._limiter = _RequestRateLimiter(1.0 / max(rate, 0.1))
        self.batch_size = max(
            1, int(batch_size or market_config.get("batch_size", 50))
        )

    def _client(self) -> Any:
        return self._sdk_client or get_groww_client(self.config)

    def _request(self, operation: Callable[[Any], Any]) -> Any:
        def limited_operation(client: Any) -> Any:
            self._limiter.wait()
            return operation(client)

        return _run_sdk_request(self._client(), limited_operation, self.config)

    @staticmethod
    def _sdk_key(symbol: str) -> tuple[str, str, str]:
        exchange, segment, trading_symbol = _parse_market_key(symbol)
        return exchange, segment, _sdk_exchange_symbol(exchange, trading_symbol)

    def get_ltp(self, symbols: str | list[str]) -> dict[str, dict[str, Any]]:
        """Fetch batched LTP values for cash and F&O symbols."""
        requested = [symbols] if isinstance(symbols, str) else list(symbols)
        if not requested:
            raise InputException("At least one Groww symbol is required for LTP.")

        groups: dict[str, list[tuple[str, str]]] = {}
        for symbol in requested:
            _, segment, sdk_key = self._sdk_key(symbol)
            groups.setdefault(segment, []).append((symbol, sdk_key))

        result: dict[str, dict[str, Any]] = {}
        for segment, entries in groups.items():
            for start in range(0, len(entries), self.batch_size):
                batch = entries[start:start + self.batch_size]
                sdk_keys = tuple(sdk_key for _, sdk_key in batch)
                response = self._request(
                    lambda sdk, keys=sdk_keys, seg=segment: sdk.get_ltp(
                        exchange_trading_symbols=keys,
                        segment=seg,
                    )
                )
                for original_symbol, sdk_key in batch:
                    record = _market_record(response, sdk_key)
                    price = record.get("ltp") or record.get("last_price") or record.get("lastTradedPrice")
                    result[original_symbol] = {
                        "last_price": _as_finite_float(price, "LTP"),
                        "last_trade_time": (
                            record.get("last_trade_time")
                            or record.get("lastTradeTime")
                            or record.get("timestamp")
                        ),
                    }
        return result

    def get_quote(self, symbol: str) -> dict[str, Any]:
        """Fetch a normalized quote including OHLC, volume, OI, and trade time."""
        exchange, segment, trading_symbol = _parse_market_key(symbol)
        response = self._request(
            lambda sdk: sdk.get_quote(
                trading_symbol=trading_symbol,
                exchange=exchange,
                segment=segment,
            )
        )
        payload = _market_record(response, _sdk_exchange_symbol(exchange, trading_symbol))
        price = payload.get("ltp") or payload.get("last_price") or payload.get("lastTradedPrice")
        raw_ohlc = payload.get("ohlc") or {}
        ohlc: dict[str, float] = {}
        if isinstance(raw_ohlc, dict):
            for field in ("open", "high", "low", "close"):
                if raw_ohlc.get(field) is not None:
                    ohlc[field] = _as_finite_float(raw_ohlc[field], f"OHLC {field}")
        return {
            "symbol": symbol,
            "last_price": _as_finite_float(price, "LTP"),
            "ohlc": ohlc,
            "volume": int(payload.get("volume") or payload.get("tradedVolume") or 0),
            "oi": int(payload.get("oi") or payload.get("openInterest") or 0),
            "depth": payload.get("depth") or {},
            "last_trade_time": (
                payload.get("last_trade_time")
                or payload.get("lastTradeTime")
                or payload.get("timestamp")
            ),
        }

    def get_quotes(self, symbols: list[str]) -> dict[str, dict[str, Any]]:
        """Fetch symbols in bounded batches, respecting the configured request rate."""
        if not symbols:
            return {}
        quotes: dict[str, dict[str, Any]] = {}
        for start in range(0, len(symbols), self.batch_size):
            for symbol in symbols[start:start + self.batch_size]:
                quotes[symbol] = self.get_quote(symbol)
        return quotes

    def get_ohlc(self, symbols: str | list[str]) -> dict[str, dict[str, float]]:
        """Fetch batched OHLC snapshots for cash and F&O symbols."""
        requested = [symbols] if isinstance(symbols, str) else list(symbols)
        if not requested:
            raise InputException("At least one Groww symbol is required for OHLC.")
        groups: dict[str, list[tuple[str, str]]] = {}
        for symbol in requested:
            _, segment, sdk_key = self._sdk_key(symbol)
            groups.setdefault(segment, []).append((symbol, sdk_key))

        result: dict[str, dict[str, float]] = {}
        for segment, entries in groups.items():
            for start in range(0, len(entries), self.batch_size):
                batch = entries[start:start + self.batch_size]
                sdk_keys = tuple(sdk_key for _, sdk_key in batch)
                response = self._request(
                    lambda sdk, keys=sdk_keys, seg=segment: sdk.get_ohlc(
                        exchange_trading_symbols=keys,
                        segment=seg,
                    )
                )
                for original_symbol, sdk_key in batch:
                    record = _market_record(response, sdk_key)
                    values = record.get("ohlc") if isinstance(record.get("ohlc"), dict) else record
                    result[original_symbol] = {
                        field: _as_finite_float(values.get(field), f"OHLC {field}")
                        for field in ("open", "high", "low", "close")
                    }
        return result

    def get_option_chain(
        self,
        underlying: str,
        expiry: str | datetime.date | None = None,
    ) -> list[dict[str, Any]]:
        """Return the nearest or requested F&O expiry chain with Groww quotes."""
        root = underlying.strip().upper()
        if not root:
            raise InputException("An F&O underlying is required.")
        instruments = _load_fno_instruments(self._client(), self.config)
        options = [
            row for row in instruments
            if str(row.get("segment") or "").upper() == "FNO"
            and str(row.get("underlying_symbol") or row.get("name") or "").upper() == root
            and str(row.get("instrument_type") or "").upper() in {"CE", "PE"}
        ]
        if not options:
            raise DataException(f"Groww has no listed F&O options for {root}.")

        requested_expiry = None
        if expiry is not None:
            requested_expiry = expiry.date() if isinstance(expiry, datetime.datetime) else (
                expiry if isinstance(expiry, datetime.date)
                else datetime.date.fromisoformat(str(expiry)[:10])
            )
        today = datetime.datetime.now(_IST).date()
        valid = [
            row for row in options
            if (listed_expiry := _instrument_expiry(row)) is not None
            and listed_expiry >= today
        ]
        if requested_expiry is not None:
            valid = [
                row for row in valid
                if _instrument_expiry(row) == requested_expiry
            ]
        elif valid:
            nearest = min(_instrument_expiry(row) for row in valid)
            valid = [row for row in valid if _instrument_expiry(row) == nearest]
        if not valid:
            raise DataException(f"No valid Groww F&O options found for {root} at {expiry}.")

        market_config = self.config.get("market_data") or {}
        strikes_each_side = max(0, int(market_config.get("option_chain_strikes_each_side", 5)))
        spot_symbol = (
            (market_config.get("spot_symbols") or {}).get(root)
            or _SPOT_SYMBOLS.get(root, root)
        )
        spot_values = self.get_ltp([f"NSE:{spot_symbol}"])
        spot = spot_values[f"NSE:{spot_symbol}"]["last_price"]
        strike_step = float(
            (self.config.get("strike_steps") or {}).get(root, 50)
        )
        atm = round(spot / strike_step) * strike_step
        lower = atm - strikes_each_side * strike_step
        upper = atm + strikes_each_side * strike_step
        selected = [
            row for row in valid
            if row.get("strike_price") is not None
            and lower <= float(row["strike_price"]) <= upper
        ]
        if not selected:
            selected = valid

        chain = []
        for row in selected:
            trading_symbol = str(row.get("trading_symbol") or "").strip()
            if not trading_symbol:
                continue
            quote = self.get_quote(f"NFO:{trading_symbol}")
            chain.append({
                "trading_symbol": trading_symbol,
                "groww_symbol": str(row.get("groww_symbol") or ""),
                "expiry": _instrument_expiry(row),
                "strike": float(row.get("strike_price") or 0),
                "option_type": str(row.get("instrument_type") or "").upper(),
                **quote,
            })
        if not chain:
            raise DataException(f"Groww returned no quoted contracts for {root}.")
        return chain

    def get_historical_candles(
        self,
        symbol: str,
        from_date: datetime.date | datetime.datetime,
        to_date: datetime.date | datetime.datetime,
        interval: str = "5minute",
    ) -> list[dict[str, Any]]:
        """Fetch normalized historical OHLCV candles by trading or Groww symbol."""
        requested = symbol.strip()
        records = _load_groww_instruments(self._client(), self.config)
        groww_symbol = requested
        exchange = "NSE"
        segment = "CASH"
        if not requested.upper().startswith("NSE-"):
            requested_exchange, requested_segment, trading_symbol = _parse_market_key(requested)
            match = next(
                (
                    row for row in records
                    if str(row.get("trading_symbol") or "").upper() == trading_symbol.upper()
                    and str(row.get("exchange") or "NSE").upper() == requested_exchange
                    and (
                        requested_segment == "CASH"
                        or str(row.get("segment") or "").upper() == "FNO"
                    )
                ),
                None,
            )
            if match is None and ":" not in requested:
                try:
                    resolved = resolve_fno_symbol(self._client(), self.config, symbol=requested)
                    groww_symbol = resolved.groww_symbol
                    segment = "FNO"
                except InputException:
                    raise InputException(f"Groww instrument {requested!r} was not found.") from None
            elif match is None:
                raise InputException(f"Groww instrument {requested!r} was not found.")
            else:
                groww_symbol = str(match.get("groww_symbol") or trading_symbol)
                segment = "FNO" if str(match.get("segment") or "").upper() == "FNO" else "CASH"
                exchange = str(match.get("exchange") or requested_exchange).upper()
        else:
            segment = "FNO"

        normalized_interval = _INTERVAL_ALIASES.get(interval.lower())
        if normalized_interval is None:
            raise InputException(f"Unsupported candle interval {interval!r}.")

        def format_datetime(value: datetime.date | datetime.datetime, end: bool) -> str:
            if isinstance(value, datetime.datetime):
                parsed = value
            else:
                clock = datetime.time(15, 30) if end else datetime.time(9, 15)
                parsed = datetime.datetime.combine(value, clock)
            return parsed.strftime("%Y-%m-%d %H:%M:%S")

        response = self._request(
            lambda sdk: sdk.get_historical_candles(
                exchange=exchange,
                segment=segment,
                groww_symbol=groww_symbol,
                start_time=format_datetime(from_date, False),
                end_time=format_datetime(to_date, True),
                candle_interval=normalized_interval,
            )
        )
        candles = _normalize_candles(response)
        if not candles:
            raise DataException(f"Groww returned no historical candles for {symbol}.")
        return candles


def _is_regular_market_session(now: datetime.datetime) -> bool:
    local_now = now.astimezone(_IST) if now.tzinfo else now.replace(tzinfo=_IST)
    return (
        local_now.weekday() < 5
        and datetime.time(9, 15) <= local_now.time().replace(tzinfo=None)
        <= datetime.time(15, 30)
    )


def _market_status(
    quote: dict[str, Any],
    now: datetime.datetime,
    stale_after_seconds: float,
) -> str:
    local_now = now.astimezone(_IST) if now.tzinfo else now.replace(tzinfo=_IST)
    if not _is_regular_market_session(local_now):
        return "CLOSED"
    trade_time = _timestamp(quote.get("last_trade_time"))
    if trade_time is None:
        return "DELAYED"
    if trade_time.date() < local_now.date():
        return "CLOSED"
    age = (local_now - trade_time).total_seconds()
    return "LIVE" if 0 <= age <= stale_after_seconds else "DELAYED"


@dataclass(frozen=True)
class MarketDataSnapshot:
    status: str
    updated_at: datetime.datetime
    quotes: dict[str, dict[str, Any]]
    errors: dict[str, str]


class GrowwPollingFeed:
    """Rate-limited live quote polling with cached close and candle replay modes."""

    def __init__(
        self,
        market_data: GrowwMarketDataClient,
        config: dict[str, Any] | None = None,
        *,
        clock: Callable[[], datetime.datetime] | None = None,
    ):
        self.market_data = market_data
        self.config = config or {}
        market_config = self.config.get("market_data") or {}
        self.mode = str(market_config.get("mode") or "live").strip().lower()
        if self.mode not in {"live", "mock"}:
            raise InputException("market_data.mode must be 'live' or 'mock'.")
        self.poll_interval = max(0.25, float(market_config.get("poll_interval_seconds", 2)))
        self.max_backoff = max(self.poll_interval, float(market_config.get("max_backoff_seconds", 30)))
        self.stale_after = max(1.0, float(market_config.get("stale_after_seconds", 60)))
        self.mock_lookback_days = max(1, int(market_config.get("mock_lookback_days", 5)))
        self.mock_interval = str(market_config.get("mock_interval", "5minute"))
        self.batch_size = max(1, int(market_config.get("batch_size", 50)))
        self._clock = clock or (lambda: datetime.datetime.now(_IST))
        self._last_quotes: dict[str, dict[str, Any]] = {}
        self._replay_candles: dict[str, list[dict[str, Any]]] = {}
        self._replay_index = 0
        self._failure_count = 0
        self._stopped = False

    def _load_replay(self, symbols: list[str], now: datetime.datetime) -> None:
        end = now.date()
        start = end - datetime.timedelta(days=self.mock_lookback_days)
        for symbol in symbols:
            if symbol in self._replay_candles:
                continue
            self._replay_candles[symbol] = self.market_data.get_historical_candles(
                symbol, start, end, self.mock_interval
            )
        if not any(self._replay_candles.values()):
            raise DataException("Mock replay has no recent candles to play.")

    def _mock_snapshot(
        self,
        symbols: list[str],
        now: datetime.datetime,
    ) -> MarketDataSnapshot:
        self._load_replay(symbols, now)
        quotes: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        for symbol in symbols:
            candles = self._replay_candles.get(symbol) or []
            if not candles:
                errors[symbol] = "No replay candles available."
                continue
            candle = candles[self._replay_index % len(candles)]
            quotes[symbol] = {
                "symbol": symbol,
                "last_price": candle["close"],
                "ohlc": {
                    "open": candle["open"],
                    "high": candle["high"],
                    "low": candle["low"],
                    "close": candle["close"],
                },
                "volume": int(candle["volume"]),
                "last_trade_time": candle["date"],
            }
        self._replay_index += 1
        return MarketDataSnapshot("MOCK", now, quotes, errors)

    def _last_close(self, symbol: str, now: datetime.datetime) -> dict[str, Any] | None:
        candles = self.market_data.get_historical_candles(
            symbol,
            now.date() - datetime.timedelta(days=7),
            now.date(),
            "day",
        )
        if not candles:
            raise DataException(f"Groww returned no daily close for {symbol}.")
        candle = candles[-1]
        return {
            "symbol": symbol,
            "last_price": candle["close"],
            "ohlc": {
                "open": candle["open"],
                "high": candle["high"],
                "low": candle["low"],
                "close": candle["close"],
            },
            "volume": int(candle["volume"]),
            "last_trade_time": candle["date"],
        }

    def poll_once(self, symbols: list[str]) -> MarketDataSnapshot:
        """Fetch one snapshot; return last known prices with explicit status on failures."""
        now = self._clock()
        local_now = now.astimezone(_IST) if now.tzinfo else now.replace(tzinfo=_IST)
        if not symbols:
            raise InputException("At least one symbol is required to poll Groww.")
        if self.mode == "mock":
            return self._mock_snapshot(symbols, local_now)

        quotes: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        ltps: dict[str, dict[str, Any]] = {}
        ohlc: dict[str, dict[str, float]] = {}
        try:
            ltps = self.market_data.get_ltp(symbols)
        except Exception as exc:
            for symbol in symbols:
                errors[symbol] = type(exc).__name__
        try:
            ohlc = self.market_data.get_ohlc(symbols)
        except Exception as exc:
            for symbol in symbols:
                errors.setdefault(symbol, type(exc).__name__)

        for symbol in symbols:
            ltp = ltps.get(symbol)
            candle = ohlc.get(symbol)
            if ltp and candle:
                quote = {
                    "symbol": symbol,
                    "last_price": ltp["last_price"],
                    "ohlc": candle,
                    "volume": int(ltp.get("volume") or 0),
                    "oi": int(ltp.get("oi") or 0),
                    "last_trade_time": ltp.get("last_trade_time"),
                }
                quotes[symbol] = quote
                self._last_quotes[symbol] = quote
                errors.pop(symbol, None)
                continue
            fallback = self._last_quotes.get(symbol)
            if fallback is None and not _is_regular_market_session(local_now):
                try:
                    fallback = self._last_close(symbol, local_now)
                except Exception as exc:
                    logger.warning(
                        "Could not load last close for %s (%s).",
                        symbol,
                        type(exc).__name__,
                    )
                    errors.setdefault(
                        symbol,
                        f"Last close unavailable ({type(exc).__name__}).",
                    )
                    fallback = self._last_quotes.get(symbol)
            if fallback is not None:
                quotes[symbol] = fallback

        status_symbol = str(
            (self.config.get("market_data") or {}).get(
                "status_symbol", "NSE:NIFTY 50"
            )
        )
        status_quote = quotes.get(status_symbol)
        if status_quote is None:
            try:
                status_quote = self.market_data.get_quote(status_symbol)
            except Exception as exc:
                errors.setdefault("__market_status__", type(exc).__name__)

        if errors:
            self._failure_count += 1
        else:
            self._failure_count = 0
        status = (
            _market_status(status_quote, local_now, self.stale_after)
            if status_quote is not None
            else "CLOSED" if not _is_regular_market_session(local_now)
            else "DELAYED"
        )
        return MarketDataSnapshot(status, local_now, quotes, errors)

    async def stream(self, symbols: list[str]) -> AsyncIterator[MarketDataSnapshot]:
        """Yield snapshots continuously, backing off on errors and resetting on recovery."""
        self._stopped = False
        while not self._stopped:
            snapshot = await asyncio.to_thread(self.poll_once, symbols)
            yield snapshot
            delay = self.poll_interval
            if snapshot.errors:
                delay = min(
                    self.max_backoff,
                    self.poll_interval * (2 ** min(self._failure_count, 8)),
                )
            await asyncio.sleep(delay)

    def stop(self) -> None:
        self._stopped = True
