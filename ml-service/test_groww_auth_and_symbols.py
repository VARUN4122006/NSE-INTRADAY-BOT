import datetime
import os
import sys
import types
import unittest
from unittest.mock import patch

import groww_interface as groww_module
from groww_interface import (
    GrowwAuthConfigurationError,
    InputException,
    PaperGroww,
    GrowwOrderBlockedError,
    create_groww,
    get_groww_client,
    resolve_fno_symbol,
)


class GrowwAuthenticationTests(unittest.TestCase):
    def setUp(self):
        self.cache_patches = [
            patch("groww_interface._GROWW_CLIENT", None),
            patch("groww_interface._GROWW_ACCESS_TOKEN", None),
            patch("groww_interface._GROWW_TOKEN_EXPIRES_AT", None),
        ]
        for cache_patch in self.cache_patches:
            cache_patch.start()

    def tearDown(self):
        for cache_patch in reversed(self.cache_patches):
            cache_patch.stop()

    @staticmethod
    def fake_sdk(token_requests):
        class FakeGrowwAPI:
            def __init__(self, token):
                self.token = token

            def get_user_profile(self):
                return {"active_segments": ["FNO"]}

            @staticmethod
            def get_access_token(**kwargs):
                token_requests.append(kwargs)
                return "generated-session-token"

        module = types.ModuleType("growwapi")
        module.GrowwAPI = FakeGrowwAPI
        return module

    def test_api_key_secret_flow_is_cached_in_memory(self):
        token_requests = []
        config = {"groww": {"api_key": "test-key", "api_secret": "test-secret"}}
        with patch.dict(
            os.environ,
            {
                "GROWW_API_KEY": "",
                "GROWW_API_SECRET": "",
                "GROWW_ACCESS_TOKEN": "",
                "GROWW_AUTH_MODE": "",
            },
        ), patch.dict(sys.modules, {"growwapi": self.fake_sdk(token_requests)}):
            first = get_groww_client(config)
            second = get_groww_client(config)

        self.assertIs(first, second)
        self.assertEqual(token_requests, [{"api_key": "test-key", "secret": "test-secret"}])
        self.assertEqual(groww_module._GROWW_ACCESS_TOKEN, "generated-session-token")
        self.assertIsNotNone(groww_module._GROWW_TOKEN_EXPIRES_AT)

    def test_sdk_client_blocks_order_methods_before_the_sdk_is_called(self):
        token_requests = []
        config = {"groww": {"api_key": "test-key", "api_secret": "test-secret"}}
        with patch.dict(
            os.environ,
            {
                "GROWW_API_KEY": "",
                "GROWW_API_SECRET": "",
                "GROWW_ACCESS_TOKEN": "",
                "GROWW_AUTH_MODE": "",
            },
        ), patch.dict(sys.modules, {"growwapi": self.fake_sdk(token_requests)}):
            client = get_groww_client(config)

        with self.assertRaises(GrowwOrderBlockedError):
            client.place_order(
                trading_symbol="NIFTY",
                quantity=1,
                transaction_type="BUY",
            )

    def test_totp_flow_requires_explicit_mode_and_uses_totp_keyword(self):
        token_requests = []
        config = {
            "groww": {
                "api_key": "test-totp-token",
                "api_secret": "JBSWY3DPEHPK3PXP",
                "auth_mode": "totp",
            }
        }
        fake_pyotp = types.ModuleType("pyotp")

        class FakeTOTP:
            def __init__(self, seed):
                self.seed = seed

            def now(self):
                return "654321"

        fake_pyotp.TOTP = FakeTOTP
        with patch.dict(
            os.environ,
            {
                "GROWW_API_KEY": "",
                "GROWW_API_SECRET": "",
                "GROWW_ACCESS_TOKEN": "",
                "GROWW_AUTH_MODE": "",
            },
        ), patch.dict(
            sys.modules,
            {"growwapi": self.fake_sdk(token_requests), "pyotp": fake_pyotp},
        ):
            get_groww_client(config)

        self.assertEqual(token_requests, [{"api_key": "test-totp-token", "totp": "654321"}])

    def test_next_token_expiry_is_six_am_ist(self):
        before_six = datetime.datetime(2026, 11, 30, 5, 59, tzinfo=groww_module._IST)
        after_six = datetime.datetime(2026, 11, 30, 6, 1, tzinfo=groww_module._IST)

        self.assertEqual(
            groww_module._next_token_expiry(before_six),
            datetime.datetime(2026, 11, 30, 6, 0, tzinfo=groww_module._IST),
        )
        self.assertEqual(
            groww_module._next_token_expiry(after_six),
            datetime.datetime(2026, 12, 1, 6, 0, tzinfo=groww_module._IST),
        )

    def test_paper_flag_uses_simulator_even_when_groww_credentials_exist(self):
        config = {
            "trading_flags": {"paper_trading": True},
            "groww": {"api_key": "test-key", "api_secret": "test-secret"},
        }
        with patch("groww_interface.get_groww_client") as get_client:
            groww = create_groww(config)

        self.assertIsInstance(groww, PaperGroww)
        get_client.assert_not_called()

    def test_live_mode_fails_closed_when_credentials_are_missing(self):
        config = {"trading_flags": {"paper_trading": False}}
        with patch.dict(
            os.environ,
            {"GROWW_API_KEY": "", "GROWW_API_SECRET": "", "GROWW_ACCESS_TOKEN": ""},
        ):
            with self.assertRaisesRegex(GrowwAuthConfigurationError, "credentials are missing"):
                create_groww(config)

    def test_totp_auth_failure_explains_credential_type(self):
        class RejectingGrowwAPI:
            @staticmethod
            def get_access_token(**kwargs):
                raise ValueError("401 unauthorized")

        fake_sdk = types.ModuleType("growwapi")
        fake_sdk.GrowwAPI = RejectingGrowwAPI
        fake_pyotp = types.ModuleType("pyotp")

        class FakeTOTP:
            def __init__(self, seed):
                pass

            def now(self):
                return "123456"

        fake_pyotp.TOTP = FakeTOTP
        config = {
            "groww": {
                "api_key": "test-key",
                "api_secret": "test-secret",
                "auth_mode": "totp",
            }
        }
        with patch.dict(
            os.environ,
            {
                "GROWW_API_KEY": "",
                "GROWW_API_SECRET": "",
                "GROWW_ACCESS_TOKEN": "",
                "GROWW_AUTH_MODE": "",
            },
        ), patch.dict(sys.modules, {"growwapi": fake_sdk, "pyotp": fake_pyotp}):
            with self.assertRaisesRegex(GrowwAuthConfigurationError, "Groww rejected TOTP authentication"):
                get_groww_client(config, force_refresh=True)


class GrowwFnoSymbolTests(unittest.TestCase):
    def setUp(self):
        self.cache_patches = [
            patch("groww_interface._GROWW_INSTRUMENTS_DATE", None),
            patch("groww_interface._GROWW_INSTRUMENTS", []),
            patch("groww_interface._FNO_INSTRUMENTS_DATE", None),
            patch("groww_interface._FNO_INSTRUMENTS", []),
        ]
        for cache_patch in self.cache_patches:
            cache_patch.start()

    def tearDown(self):
        for cache_patch in reversed(self.cache_patches):
            cache_patch.stop()

    def test_underlying_resolves_nearest_configured_option_and_caches_master(self):
        today = datetime.datetime.now(groww_module._IST).date()
        soon = (today + datetime.timedelta(days=2)).isoformat()
        later = (today + datetime.timedelta(days=7)).isoformat()
        rows = [
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "PE",
                "expiry_date": soon,
                "strike_price": 25000,
                "trading_symbol": "NIFTY26DEC25000PE",
                "groww_symbol": "NSE-NIFTY-26Dec26-25000-PE",
            },
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "PE",
                "expiry_date": later,
                "strike_price": 25000,
                "trading_symbol": "NIFTY2JAN25000PE",
                "groww_symbol": "NSE-NIFTY-02Jan27-25000-PE",
            },
            {
                "segment": "CASH",
                "underlying_symbol": "NIFTY",
                "instrument_type": "PE",
                "expiry_date": soon,
                "strike_price": 25000,
                "trading_symbol": "NOT-FNO",
                "groww_symbol": "NOT-FNO",
            },
        ]

        class FakeGroww:
            calls = 0

            def get_all_instruments(self):
                self.calls += 1
                return rows

        client = FakeGroww()
        config = {
            "groww": {
                "fno_contract": {
                    "type": "option",
                    "option_type": "PE",
                    "strike": 25000,
                }
            }
        }
        with patch.dict(os.environ, {"GROWW_FNO_SYMBOL": ""}):
            first = resolve_fno_symbol(client, config, symbol="NIFTY")
            second = resolve_fno_symbol(client, config, symbol="NIFTY")

        self.assertEqual(first.trading_symbol, "NIFTY26DEC25000PE")
        self.assertEqual(first.groww_symbol, "NSE-NIFTY-26Dec26-25000-PE")
        self.assertEqual(first, second)
        self.assertEqual(client.calls, 1)

    def test_full_contract_must_exist_in_groww_instrument_master(self):
        class FakeGroww:
            def get_all_instruments(self):
                return [{
                    "segment": "FNO",
                    "underlying_symbol": "NIFTY",
                    "instrument_type": "CE",
                    "expiry_date": "2027-01-01",
                    "strike_price": 25000,
                    "trading_symbol": "NIFTY27JAN25000CE",
                    "groww_symbol": "NSE-NIFTY-01Jan27-25000-CE",
                }]

        with self.assertRaisesRegex(InputException, "contract .* was not found"):
            resolve_fno_symbol(FakeGroww(), {}, symbol="UNKNOWN27JAN25000CE")

    def test_future_and_atm_option_selection_are_configurable(self):
        today = datetime.datetime.now(groww_module._IST).date()
        expiry = (today + datetime.timedelta(days=3)).isoformat()
        rows = [
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "FUT",
                "expiry_date": expiry,
                "trading_symbol": "NIFTY26DECFUT",
                "groww_symbol": "NSE-NIFTY-29Dec26-FUT",
            },
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "CE",
                "expiry_date": expiry,
                "strike_price": 25000,
                "trading_symbol": "NIFTY26DEC25000CE",
                "groww_symbol": "NSE-NIFTY-29Dec26-25000-CE",
            },
            {
                "segment": "FNO",
                "underlying_symbol": "NIFTY",
                "instrument_type": "CE",
                "expiry_date": expiry,
                "strike_price": 25050,
                "trading_symbol": "NIFTY26DEC25050CE",
                "groww_symbol": "NSE-NIFTY-29Dec26-25050-CE",
            },
        ]

        class FakeGroww:
            def get_all_instruments(self):
                return rows

            def get_ltp(self, segment, exchange_trading_symbols):
                return {"NSE_NIFTY": 25040.0}

        client = FakeGroww()
        with patch.dict(os.environ, {"GROWW_FNO_SYMBOL": ""}):
            future = resolve_fno_symbol(
                client,
                {"groww": {"fno_contract": {"underlying": "NIFTY", "type": "future"}}},
            )
            option = resolve_fno_symbol(
                client,
                {
                    "groww": {
                        "fno_contract": {
                            "underlying": "NIFTY",
                            "type": "option",
                            "option_type": "CE",
                            "strike": "ATM",
                        }
                    }
                },
            )

        self.assertEqual(future.trading_symbol, "NIFTY26DECFUT")
        self.assertEqual(option.trading_symbol, "NIFTY26DEC25050CE")


if __name__ == "__main__":
    unittest.main()
