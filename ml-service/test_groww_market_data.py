import datetime
import unittest
from unittest.mock import call, patch

from groww_interface import DataException, LiveGroww, TokenException, create_groww


class LiveGrowwMarketDataTests(unittest.TestCase):
    def test_ltp_sends_bearer_and_maps_cash_and_fno_symbols(self):
        groww = LiveGroww(access_token="test-bearer")
        payloads = [
            {"payload": {"ltp": 24500.5, "instrumentToken": 123}},
            {"payload": {"lastTradedPrice": 125.25, "exchangeToken": 456}},
        ]

        with patch.object(groww, "_get", side_effect=payloads) as get:
            result = groww.ltp(["NSE:NIFTY 50", "NFO:NIFTY26DEC24500CE"])

        self.assertEqual(groww._session.headers["Authorization"], "Bearer test-bearer")
        self.assertEqual(result["NSE:NIFTY 50"]["last_price"], 24500.5)
        self.assertEqual(result["NFO:NIFTY26DEC24500CE"]["last_price"], 125.25)
        self.assertEqual(
            get.call_args_list,
            [
                call("/v1/live-data/quote", params={
                    "exchange": "NSE",
                    "segment": "CASH",
                    "trading_symbol": "NIFTY 50",
                }),
                call("/v1/live-data/quote", params={
                    "exchange": "NSE",
                    "segment": "FNO",
                    "trading_symbol": "NIFTY26DEC24500CE",
                }),
            ],
        )

    def test_quote_returns_actual_ohlc_values(self):
        groww = LiveGroww(access_token="test-bearer")
        response = {
            "payload": {
                "ltp": 101.5,
                "ohlc": {"open": 99, "high": 103, "low": 98, "close": 100},
                "volume": 1200,
            }
        }

        with patch.object(groww, "_get", return_value=response):
            result = groww.quote("NSE:ABC")

        self.assertEqual(result["NSE:ABC"]["last_price"], 101.5)
        self.assertEqual(
            result["NSE:ABC"]["ohlc"],
            {"open": 99.0, "high": 103.0, "low": 98.0, "close": 100.0},
        )

    def test_missing_ohlc_raises_instead_of_returning_a_fake_snapshot(self):
        groww = LiveGroww(access_token="test-bearer")

        with patch.object(groww, "_get", return_value={"payload": {"ltp": 101.5}}):
            with self.assertRaises(DataException):
                groww.quote("NSE:ABC")

    def test_token_only_factory_uses_the_supplied_bearer_token(self):
        with patch.dict(
            "os.environ",
            {"GROWW_API_KEY": "", "GROWW_API_SECRET": "", "GROWW_ACCESS_TOKEN": ""},
        ), patch("groww_interface.get_groww_client"), patch(
            "groww_interface._GROWW_ACCESS_TOKEN", "test-bearer"
        ):
            groww = create_groww(
                {
                    "trading_flags": {"paper_trading": False},
                    "groww": {"access_token": "test-bearer"},
                }
            )

        self.assertIsInstance(groww, LiveGroww)
        self.assertEqual(groww._session.headers["Authorization"], "Bearer test-bearer")

    def test_market_data_requires_a_bearer_token(self):
        groww = LiveGroww()

        with self.assertRaises(TokenException):
            groww.ltp("NSE:ABC")

    def test_auth_error_refreshes_token_and_retries_once(self):
        groww = LiveGroww(
            api_key="test-key",
            api_secret="test-secret",
            access_token="expired-token",
        )

        class Response:
            def __init__(self, status_code):
                self.status_code = status_code

            def json(self):
                return {"status": "SUCCESS", "payload": {"ltp": 12.5}}

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError("unexpected HTTP error")

        with patch.object(groww._session, "get", side_effect=[Response(401), Response(200)]) as get, patch(
            "groww_interface.get_groww_client"
        ) as refresh, patch("groww_interface._GROWW_ACCESS_TOKEN", "refreshed-token"):
            result = groww._get("/v1/live-data/quote")

        self.assertEqual(result["payload"]["ltp"], 12.5)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(groww._session.headers["Authorization"], "Bearer refreshed-token")
        refresh.assert_called_once()
        self.assertTrue(refresh.call_args.kwargs["force_refresh"])

    def test_numeric_ltp_token_resolves_through_groww_instrument_master(self):
        groww = LiveGroww(access_token="test-bearer")
        groww._instruments_by_token[264] = {
            "exchange": "NSE",
            "segment": "NSE-INDICES",
            "tradingsymbol": "INDIA VIX",
        }

        with patch.object(
            groww, "_get", return_value={"payload": {"ltp": 14.2}}
        ) as get:
            result = groww.ltp("264")

        self.assertEqual(result["264"]["last_price"], 14.2)
        get.assert_called_once_with(
            "/v1/live-data/quote",
            params={
                "exchange": "NSE",
                "segment": "CASH",
                "trading_symbol": "INDIA VIX",
            },
        )

    def test_historical_token_resolves_to_its_actual_trading_symbol(self):
        groww = LiveGroww(access_token="test-bearer")
        groww._instruments_by_token[264] = {
            "exchange": "NSE",
            "segment": "NSE-INDICES",
            "tradingsymbol": "INDIA VIX",
        }

        with patch.object(groww, "_get", return_value={"payload": {"candles": []}}) as get:
            groww.historical_data(
                264,
                datetime.date(2026, 11, 1),
                datetime.date(2026, 11, 2),
                "day",
            )

        self.assertEqual(get.call_args.kwargs["params"]["trading_symbol"], "INDIA VIX")
        self.assertEqual(get.call_args.kwargs["params"]["segment"], "CASH")


if __name__ == "__main__":
    unittest.main()
