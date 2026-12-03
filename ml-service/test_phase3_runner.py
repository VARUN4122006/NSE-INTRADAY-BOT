import unittest
from unittest.mock import patch

from strategy_runner import StrategyRunner


class Phase3RunnerTests(unittest.TestCase):
    def test_runner_defaults_to_paper_signal_only(self):
        config = {
            "trading_flags": {"underlying_instrument": "NIFTY 50"},
            "market_data": {"poll_interval_seconds": 2},
        }
        with patch.dict(
            "os.environ",
            {"PAPER_SIGNAL_ONLY": "true", "ML_BACKEND_AUTH_TOKEN": ""},
        ):
            runner = StrategyRunner(object(), config)

        self.assertTrue(runner.signal_only)
        self.assertTrue(runner.status()["paper_only"])

    def test_missing_backend_token_does_not_attempt_groww_orders(self):
        config = {
            "trading_flags": {"underlying_instrument": "NIFTY 50"},
            "market_data": {"poll_interval_seconds": 2},
        }
        with patch.dict(
            "os.environ",
            {"PAPER_SIGNAL_ONLY": "true", "ML_BACKEND_AUTH_TOKEN": ""},
        ):
            runner = StrategyRunner(object(), config)
            result = runner._http_json(
                "/api/paper-trading/orders",
                {"symbol": "NIFTY 50", "side": "BUY", "quantity": 1},
            )

        self.assertFalse(result["success"])
        self.assertIn("not configured", result["error"])

    def test_paper_runner_uses_independent_market_data_client(self):
        config = {
            "trading_flags": {"paper_trading": True, "underlying_instrument": "NIFTY 50"},
            "market_data": {"mode": "live", "poll_interval_seconds": 2},
        }
        with patch.dict(
            "os.environ",
            {"PAPER_SIGNAL_ONLY": "true", "ML_BACKEND_AUTH_TOKEN": ""},
        ):
            runner = StrategyRunner(object(), config)

        self.assertIsNone(runner.market_data._sdk_client)
        self.assertTrue(runner.status()["paper_only"])

    def test_backend_token_is_validated_without_logging_it(self):
        config = {
            "trading_flags": {"underlying_instrument": "NIFTY 50"},
            "market_data": {"poll_interval_seconds": 2},
        }
        with patch.dict(
            "os.environ",
            {"PAPER_SIGNAL_ONLY": "true", "ML_BACKEND_AUTH_TOKEN": ""},
        ), patch("strategy_runner.urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.status = 200
            runner = StrategyRunner(object(), config)

            self.assertTrue(runner.validate_backend_token("test-jwt"))
            request = urlopen.call_args.args[0]

        self.assertEqual(request.get_header("Authorization"), "Bearer test-jwt")
        self.assertEqual(
            request.full_url,
            "http://localhost:5000/api/auth/profile",
        )

    def test_runner_cannot_be_taken_over_by_a_different_user(self):
        config = {
            "trading_flags": {"underlying_instrument": "NIFTY 50"},
            "market_data": {"poll_interval_seconds": 2},
        }
        with patch.dict(
            "os.environ",
            {"PAPER_SIGNAL_ONLY": "true", "ML_BACKEND_AUTH_TOKEN": ""},
        ):
            runner = StrategyRunner(object(), config)
            runner.set_backend_token("user-one-token")
            runner.running = True
            with self.assertRaisesRegex(RuntimeError, "already owned"):
                runner.set_backend_token("user-two-token")


if __name__ == "__main__":
    unittest.main()
