"""Groww quote polling and strategy-to-paper-broker signal runner."""

from __future__ import annotations

import asyncio
import datetime
import hmac
import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

import pandas as pd

from groww_interface import GrowwMarketDataOnlyError
from groww_market_data import GrowwMarketDataClient, GrowwPollingFeed
from indicators import calculate_cpr
from indicator_calculator import calculate_all_indicators
from strategy_factory import get_strategy

logger = logging.getLogger(__name__)


class StrategyRunner:
    def __init__(self, groww: Any, config: dict[str, Any]) -> None:
        self.groww = groww
        self.config = config
        trading_flags = config.get("trading_flags") or {}
        self.symbol = str(trading_flags.get("underlying_instrument") or "NIFTY 50")
        self.strategy_name = str(trading_flags.get("active_strategy") or "Gemini_Default")
        self.interval = str(trading_flags.get("chart_timeframe") or "5minute")
        self.running = False
        self.signal_only = os.getenv("PAPER_SIGNAL_ONLY", "true").strip().lower() not in {
            "0",
            "false",
            "no",
        }
        self.backend_url = os.getenv("ML_BACKEND_URL", "http://localhost:5000").rstrip("/")
        self.auth_token = os.getenv("ML_BACKEND_AUTH_TOKEN", "").strip()
        self.interval_seconds = max(
            1.0,
            float((config.get("market_data") or {}).get("poll_interval_seconds", 5)),
        )
        # Market-data authentication is independent of the legacy strategy
        # broker object: paper execution must not force quotes to be simulated.
        self.market_data = GrowwMarketDataClient(config)
        self.feed = GrowwPollingFeed(self.market_data, config)
        self.strategy = get_strategy(self.strategy_name, groww, config)
        self.latest_signals: list[dict[str, Any]] = []
        self.latest_indicators: dict[str, Any] = {}
        self.latest_status = "STOPPED"
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        self.latest_status = "STARTING"
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self.running = False
        self.latest_status = "STOPPED"
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "status": self.latest_status,
            "strategy": self.strategy_name,
            "symbol": self.symbol,
            "signal_only": self.signal_only,
            "paper_only": True,
            "latest_signals": self.latest_signals[:50],
            "latest_indicators": self.latest_indicators,
        }

    def set_backend_token(self, token: str) -> None:
        if self.running and not hmac.compare_digest(token, self.auth_token):
            raise RuntimeError("The runner is already owned by another backend user.")
        self.auth_token = token

    def owns_backend_token(self, token: str) -> bool:
        return bool(self.auth_token) and hmac.compare_digest(token, self.auth_token)

    def validate_backend_token(self, token: str) -> bool:
        request = urllib.request.Request(
            f"{self.backend_url}/api/auth/profile",
            headers={"Authorization": f"Bearer {token}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return 200 <= response.status < 300
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
            return False

    def _http_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.auth_token:
            return {"success": False, "error": "Backend JWT is not configured"}
        request = urllib.request.Request(
            f"{self.backend_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.auth_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            logger.warning("Backend paper-bridge request failed: %s", type(exc).__name__)
            return {"success": False, "error": type(exc).__name__}

    async def _push_quote(self, snapshot: Any) -> None:
        for symbol, quote in snapshot.quotes.items():
            source = snapshot.status
            if source not in {"LIVE", "DELAYED", "CLOSED", "MOCK"}:
                source = "DELAYED"
            payload = {
                "symbol": symbol,
                "price": float(quote["last_price"]),
                "change": float(
                    quote.get("ohlc", {}).get("close", quote["last_price"])
                    - quote.get("ohlc", {}).get("open", quote["last_price"])
                ),
                "source": source,
            }
            await asyncio.to_thread(
                self._http_json,
                "/api/paper-trading/quotes",
                payload,
            )

    async def _record_signal(
        self,
        action: str,
        reason: str,
        confidence: float,
        executed: bool,
        paper_order_id: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "strategy": self.strategy_name,
            "symbol": self.symbol,
            "action": action,
            "reason": reason,
            "confidence": confidence,
            "executed": executed,
            "paperOrderId": paper_order_id,
        }
        result = await asyncio.to_thread(
            self._http_json,
            "/api/paper-trading/signals",
            payload,
        )
        record = dict(payload)
        record["timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        record["backend_recorded"] = bool(result.get("success"))
        self.latest_signals.insert(0, record)
        self.latest_signals = self.latest_signals[:50]
        return record

    async def _place_paper_order(self, action: str) -> str | None:
        if self.signal_only:
            return None
        quantity = int((self.config.get("paper_execution") or {}).get("quantity") or 1)
        stop_loss = (self.config.get("paper_execution") or {}).get("stop_loss")
        target = (self.config.get("paper_execution") or {}).get("target")
        payload: dict[str, Any] = {
            "symbol": self.symbol,
            "side": action,
            "quantity": quantity,
            "orderType": "MARKET",
        }
        if stop_loss is not None:
            payload["stopLoss"] = float(stop_loss)
        if target is not None:
            payload["target"] = float(target)
        result = await asyncio.to_thread(
            self._http_json,
            "/api/paper-trading/orders",
            payload,
        )
        if not result.get("success"):
            return None
        data = result.get("data") or {}
        order = data.get("order") or {}
        return str(order.get("id") or "") or None

    def _candles_to_dataframe(self, candles: list[dict[str, Any]]) -> pd.DataFrame:
        rows = []
        for candle in candles:
            rows.append({
                "date": candle["date"],
                "open": candle["open"],
                "high": candle["high"],
                "low": candle["low"],
                "close": candle["close"],
                "volume": candle["volume"],
            })
        frame = pd.DataFrame(rows)
        if not frame.empty:
            frame["date"] = pd.to_datetime(frame["date"])
            frame = frame.set_index("date").sort_index()
        return frame

    async def evaluate_once(self) -> dict[str, Any]:
        now = datetime.datetime.now()
        candles = await asyncio.to_thread(
            self.market_data.get_historical_candles,
            self.symbol,
            now.date() - datetime.timedelta(days=5),
            now.date(),
            self.interval,
        )
        frame = self._candles_to_dataframe(candles)
        if len(frame) < 50:
            return await self._record_signal(
                "HOLD",
                "Not enough historical bars to evaluate indicators.",
                0.0,
                False,
            )

        frame = calculate_all_indicators(frame.reset_index(), self.config)
        previous = frame.iloc[-21:-1] if len(frame) >= 21 else frame.iloc[:-1]
        cpr_pivots = calculate_cpr(previous)
        sentiment = "Neutral"
        raw_action = self.strategy.generate_signals(
            frame,
            sentiment,
            index=len(frame) - 1,
            cpr_pivots=cpr_pivots,
        )
        action = raw_action if raw_action in {"BUY", "SELL", "EXIT"} else "HOLD"
        reason = getattr(self.strategy, "_last_hold_reason", "")
        if action != "HOLD":
            reason = f"{self.strategy_name} generated {action}."
        elif not reason:
            reason = "No entry condition was met."

        last = frame.iloc[-1]
        self.latest_indicators = {
            key: (None if pd.isna(last.get(key)) else float(last.get(key)))
            for key in ("close", "rsi", "ema_20", "ema_50", "vwap", "atr", "adx")
            if key in frame.columns
        }

        paper_order_id = None
        if action in {"BUY", "SELL"}:
            paper_order_id = await self._place_paper_order(action)

        return await self._record_signal(
            action,
            reason,
            0.7 if action in {"BUY", "SELL"} else 0.5,
            paper_order_id is not None,
            paper_order_id,
        )

    async def _loop(self) -> None:
        while self.running:
            try:
                snapshot = await asyncio.to_thread(
                    self.feed.poll_once,
                    [self.symbol],
                )
                await self._push_quote(snapshot)
                self.latest_status = snapshot.status
                if snapshot.status != "CLOSED":
                    await self.evaluate_once()
            except asyncio.CancelledError:
                raise
            except GrowwMarketDataOnlyError:
                logger.error("Groww order mutation blocked; runner remains read-only.")
                self.latest_status = "ERROR"
            except Exception as exc:
                logger.warning("Strategy runner poll failed: %s", type(exc).__name__)
                self.latest_status = "DELAYED"
            await asyncio.sleep(self.interval_seconds)
