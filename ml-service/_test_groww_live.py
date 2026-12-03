"""Safe Groww market-data smoke test; this script never places orders."""

import os
import sys

import yaml
from dotenv import load_dotenv

from groww_interface import (
    GrowwAuthConfigurationError,
    _run_sdk_request,
    get_groww_client,
    resolve_fno_symbol,
)


def _safe_error_message(error: Exception, config: dict | None = None) -> str:
    message = str(error)
    for name in ("GROWW_API_KEY", "GROWW_API_SECRET", "GROWW_ACCESS_TOKEN"):
        secret = os.environ.get(name, "").strip()
        if secret:
            message = message.replace(secret, "[redacted]")
    groww_config = (config or {}).get("groww") or {}
    for name in ("api_key", "api_secret", "access_token"):
        secret = str(groww_config.get(name) or "").strip()
        if secret and not secret.startswith("${"):
            message = message.replace(secret, "[redacted]")
    return message


def main() -> int:
    service_dir = os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(service_dir, ".env"), override=False)
    config_path = os.path.join(service_dir, "config.yaml")
    config = {}
    try:
        with open(config_path, "r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file) or {}
        if not isinstance(config, dict):
            raise ValueError("config.yaml must contain a YAML mapping.")

        groww = get_groww_client(config)
        contract = resolve_fno_symbol(groww, config)
        print(f"Resolved contract: {contract.trading_symbol} ({contract.groww_symbol})")

        def fetch_quote(client):
            ltp = client.get_ltp(
                segment=client.SEGMENT_FNO,
                exchange_trading_symbols=f"NSE_{contract.trading_symbol}",
            )
            quote = client.get_quote(
                exchange=client.EXCHANGE_NSE,
                segment=client.SEGMENT_FNO,
                trading_symbol=contract.trading_symbol,
            )
            return ltp, quote

        ltp, quote = _run_sdk_request(groww, fetch_quote, config)
        print(f"LTP: {ltp}")
        print(f"Quote (LTP + OHLC): {quote}")
        return 0
    except Exception as exc:
        message = _safe_error_message(exc, config)
        if isinstance(exc, GrowwAuthConfigurationError):
            print(f"Groww authentication/configuration failed: {message}", file=sys.stderr)
        else:
            print(f"Groww live-data smoke test failed: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
