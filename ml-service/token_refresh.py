"""Validate Groww credentials using an in-memory SDK session."""

import sys

from groww_interface import GrowwAuthConfigurationError, get_groww_client


def main() -> int:
    try:
        get_groww_client(force_refresh=True)
    except GrowwAuthConfigurationError as exc:
        print(f"Groww authentication failed: {exc}")
        return 1
    except Exception as exc:
        print(f"Groww authentication failed ({type(exc).__name__}); check network and API permissions.")
        return 1

    print("Groww session validated. The access token was kept in memory and was not written to disk.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
