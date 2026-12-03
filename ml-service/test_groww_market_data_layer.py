import datetime
import unittest
from unittest.mock import patch

from groww_interface import (
    GrowwMarketDataOnlyError,
    GrowwOrderBlockedError,
    LiveGroww,
    _ReadOnlyGrowwSDKClient,
)
from groww_market_data import (
    GrowwMarketDataClient,
    GrowwPollingFeed,
)


_IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


class FakeSDK:
    def __init__(self):
        self.ltp_calls = []
        self.quote_calls = []
        self.instrument_calls = 0
        self.candle_calls = []
        self.expiry = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()

    def get_ltp(self, exchange_trading_symbols, segment):
        self.ltp_calls.append((exchange_trading_symbols, segment))
        return {
            "payload": {
                symbol: {
                    "ltp": 101.25 if symbol.endswith("ABC") else 100.0,
                    "lastTradeTime": "2026-12-01T10:00:00+05:30",
                }
                for symbol in exchange_trading_symbols
            }
        }

    def get_ohlc(self, exchange_trading_symbols, segment):
        return {
            "payload": {
                symbol: {"open": 99, "high": 103, "low": 98, "close": 100}
                for symbol in exchange_trading_symbols
            }
        }

    def get_quote(self, trading_symbol, exchange, segment):
        self.quote_calls.append((trading_symbol, exchange, segment))
        return {
            "payload": {
                "ltp": 101.25,
                "ohlc": {"open": 99, "high": 103, "low": 98, "close": 100},
                "volume": 1200,
                "oi": 450,
                "lastTradeTime": "2026-12-01T10:00:00+05:30",
            }
        }

    def get_all_instruments(self):
        self.instrument_calls += 1
        return [
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "CE",
                "expiry_date": self.expiry,
                "strike_price": 100,
                "trading_symbol": "NIFTYCE100",
                "groww_symbol": "NSE-NIFTY-CE100",
            },
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "PE",
                "expiry_date": self.expiry,
                "strike_price": 100,
                "trading_symbol": "NIFTYPE100",
                "groww_symbol": "NSE-NIFTY-PE100",
            },
            {
                "segment": "CASH",
                "underlying_symbol": "NIFTY",
                "instrument_type": "CE",
                "expiry_date": self.expiry,
                "strike_price": 100,
                "trading_symbol": "NOT-FNO",
                "groww_symbol": "NOT-FNO",
            },
            {
                "segment": "CASH",
                "exchange": "NSE",
                "trading_symbol": "ABC",
                "groww_symbol": "NSE-ABC",
            },
        ]

    def get_historical_candles(
        self, exchange, segment, groww_symbol, start_time, end_time, candle_interval
    ):
        self.candle_calls.append((exchange, segment, groww_symbol, candle_interval))
        return {
            "payload": {
                "candles": [
                    [1796112000, 98, 102, 97, 101, 500],
                    [1796112300, 101, 105, 100, 104, 650],
                ]
            }
        }


class GrowwReadOnlyTests(unittest.TestCase):
    def test_account_reads_are_allowed_without_exposing_order_mutations(self):
        class AccountSDK:
            def get_holdings_for_user(self, timeout=None):
                return {"holdings": []}

            def get_positions_for_user(self, segment=None, timeout=None):
                return {"positions": []}

            def get_available_margin_details(self, timeout=None):
                return {"clear_cash": 100.0}

            def place_order(self, **params):
                raise AssertionError("Order mutation must not be called.")

        sdk = _ReadOnlyGrowwSDKClient(AccountSDK())

        self.assertEqual(sdk.get_holdings_for_user(timeout=10), {"holdings": []})
        self.assertEqual(sdk.get_positions_for_user(timeout=10), {"positions": []})
        self.assertEqual(sdk.get_available_margin_details(timeout=10), {"clear_cash": 100.0})
        with self.assertRaises(GrowwOrderBlockedError):
            sdk.place_order(trading_symbol="RELIANCE", quantity=1)

    def test_live_order_modify_cancel_and_non_market_endpoints_are_blocked(self):
        groww = LiveGroww(access_token="test-token")
        with patch.object(groww, "_post") as post, patch.object(groww, "_put") as put, patch.object(
            groww, "_delete"
        ) as delete:
            with self.assertRaises(GrowwOrderBlockedError):
                groww.place_order(tradingsymbol="NIFTY", quantity=1)
            with self.assertRaises(GrowwOrderBlockedError):
                groww.modify_order("regular", "test-order", price=100)
            with self.assertRaises(GrowwOrderBlockedError):
                groww.cancel_order("regular", "test-order")

        post.assert_not_called()
        put.assert_not_called()
        delete.assert_not_called()
        with self.assertRaises(GrowwOrderBlockedError):
            groww._request("POST", "/v1/order/create", json_body={})
        with self.assertRaises(GrowwMarketDataOnlyError):
            groww._get("/v1/portfolio/positions")


class GrowwMarketDataClientTests(unittest.TestCase):
    def setUp(self):
        self.sdk = FakeSDK()
        self.instrument_cache_patches = [
            patch("groww_interface._GROWW_INSTRUMENTS_DATE", None),
            patch("groww_interface._GROWW_INSTRUMENTS", []),
            patch("groww_interface._FNO_INSTRUMENTS_DATE", None),
            patch("groww_interface._FNO_INSTRUMENTS", []),
        ]
        for cache_patch in self.instrument_cache_patches:
            cache_patch.start()
        self.client = GrowwMarketDataClient(
            {"market_data": {"option_chain_strikes_each_side": 0}},
            sdk_client=self.sdk,
            request_rate_per_second=100000,
            batch_size=10,
        )

    def tearDown(self):
        for cache_patch in reversed(self.instrument_cache_patches):
            cache_patch.stop()

    def test_ltp_batches_symbols_by_market_segment(self):
        values = self.client.get_ltp(["NSE:ABC", "NFO:NIFTYCE100"])

        self.assertEqual(values["NSE:ABC"]["last_price"], 101.25)
        self.assertEqual(values["NFO:NIFTYCE100"]["last_price"], 100.0)
        self.assertEqual(len(self.sdk.ltp_calls), 2)
        self.assertEqual(
            {segment for _, segment in self.sdk.ltp_calls},
            {"CASH", "FNO"},
        )

    def test_quote_returns_ltp_ohlc_depth_fields_and_timestamp(self):
        quote = self.client.get_quote("NFO:NIFTYCE100")

        self.assertEqual(quote["last_price"], 101.25)
        self.assertEqual(quote["ohlc"]["close"], 100)
        self.assertEqual(quote["volume"], 1200)
        self.assertEqual(quote["oi"], 450)
        self.assertEqual(quote["last_trade_time"], "2026-12-01T10:00:00+05:30")

    def test_option_chain_filters_fno_and_expiry_and_returns_contract_quotes(self):
        with patch("groww_interface._FNO_INSTRUMENTS_DATE", None), patch(
            "groww_interface._FNO_INSTRUMENTS", []
        ):
            chain = self.client.get_option_chain("NIFTY", self.sdk.expiry)

        self.assertEqual({row["trading_symbol"] for row in chain}, {"NIFTYCE100", "NIFTYPE100"})
        self.assertTrue(all(row["last_price"] == 101.25 for row in chain))

    def test_historical_candles_resolve_symbols_and_normalize_payload(self):
        candles = self.client.get_historical_candles(
            "NSE:ABC",
            datetime.date(2026, 12, 1),
            datetime.date(2026, 12, 1),
            "5m",
        )

        self.assertEqual(len(candles), 2)
        self.assertEqual(candles[-1]["close"], 104)
        self.assertEqual(self.sdk.candle_calls[-1][2:], ("NSE-ABC", "5minute"))
        self.client.get_historical_candles(
            "NSE:ABC",
            datetime.date(2026, 12, 1),
            datetime.date(2026, 12, 1),
            "5minute",
        )
        self.assertEqual(self.sdk.instrument_calls, 1)


class GrowwPollingFeedTests(unittest.TestCase):
    class FakeMarketData:
        def __init__(self):
            self.historical_calls = 0
            self.fail_live_quotes = False
            self.replay = [
                {
                    "date": datetime.datetime(2026, 12, 1, 10, 0, tzinfo=_IST),
                    "open": 99,
                    "high": 102,
                    "low": 98,
                    "close": 101,
                    "volume": 300,
                },
                {
                    "date": datetime.datetime(2026, 12, 1, 10, 5, tzinfo=_IST),
                    "open": 101,
                    "high": 104,
                    "low": 100,
                    "close": 103,
                    "volume": 400,
                },
            ]
            self.trade_time = datetime.datetime(2026, 12, 1, 10, 0, tzinfo=_IST)

        def get_ltp(self, symbols):
            if self.fail_live_quotes:
                raise RuntimeError("unavailable")
            return {symbol: {"last_price": 101, "last_trade_time": self.trade_time} for symbol in symbols}

        def get_ohlc(self, symbols):
            if self.fail_live_quotes:
                raise RuntimeError("unavailable")
            return {
                symbol: {"open": 99, "high": 102, "low": 98, "close": 100}
                for symbol in symbols
            }

        def get_quote(self, symbol):
            return {"last_trade_time": self.trade_time, "last_price": 101}

        def get_historical_candles(self, symbol, start, end, interval):
            self.historical_calls += 1
            return self.replay

    def test_live_poll_uses_batch_data_and_reports_live_status(self):
        now = datetime.datetime(2026, 12, 1, 10, 1, tzinfo=_IST)
        market_data = self.FakeMarketData()
        feed = GrowwPollingFeed(
            market_data,
            {"market_data": {"status_symbol": "NSE:NIFTY 50"}},
            clock=lambda: now,
        )

        snapshot = feed.poll_once(["NSE:ABC"])

        self.assertEqual(snapshot.status, "LIVE")
        self.assertEqual(snapshot.quotes["NSE:ABC"]["last_price"], 101)

    def test_previous_day_quote_during_session_is_market_closed(self):
        now = datetime.datetime(2026, 12, 1, 11, 0, tzinfo=_IST)
        market_data = self.FakeMarketData()
        market_data.trade_time = datetime.datetime(2026, 11, 30, 15, 20, tzinfo=_IST)
        feed = GrowwPollingFeed(market_data, clock=lambda: now)

        snapshot = feed.poll_once(["NSE:ABC"])

        self.assertEqual(snapshot.status, "CLOSED")

    def test_closed_market_uses_last_daily_close_and_exposes_quote_failure(self):
        now = datetime.datetime(2026, 12, 1, 17, 0, tzinfo=_IST)
        market_data = self.FakeMarketData()
        market_data.fail_live_quotes = True
        feed = GrowwPollingFeed(market_data, clock=lambda: now)

        snapshot = feed.poll_once(["NSE:ABC"])

        self.assertEqual(snapshot.status, "CLOSED")
        self.assertEqual(snapshot.quotes["NSE:ABC"]["last_price"], 103)
        self.assertEqual(snapshot.errors["NSE:ABC"], "RuntimeError")

    def test_mock_mode_replays_recent_candles_in_order(self):
        now = datetime.datetime(2026, 12, 1, 17, 0, tzinfo=_IST)
        market_data = self.FakeMarketData()
        feed = GrowwPollingFeed(
            market_data,
            {"market_data": {"mode": "mock"}},
            clock=lambda: now,
        )

        first = feed.poll_once(["NSE:ABC"])
        second = feed.poll_once(["NSE:ABC"])

        self.assertEqual(first.status, "MOCK")
        self.assertEqual(first.quotes["NSE:ABC"]["last_price"], 101)
        self.assertEqual(second.quotes["NSE:ABC"]["last_price"], 103)
        self.assertEqual(market_data.historical_calls, 1)

    def test_mock_replay_loads_symbols_added_to_watchlist(self):
        now = datetime.datetime(2026, 12, 1, 17, 0, tzinfo=_IST)
        market_data = self.FakeMarketData()
        feed = GrowwPollingFeed(
            market_data,
            {"market_data": {"mode": "mock"}},
            clock=lambda: now,
        )

        feed.poll_once(["NSE:ABC"])
        snapshot = feed.poll_once(["NSE:ABC", "NSE:XYZ"])

        self.assertIn("NSE:XYZ", snapshot.quotes)
        self.assertEqual(market_data.historical_calls, 2)

if __name__ == "__main__":
    unittest.main()
