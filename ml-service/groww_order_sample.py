"""Print an order preview only; this sample intentionally never submits orders."""

import argparse


def main() -> int:
    parser = argparse.ArgumentParser(description="Show a safe, non-submitting Groww order preview.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="required acknowledgement that this script must not send an order",
    )
    args = parser.parse_args()
    if not args.dry_run:
        parser.error("This sample is dry-run only. Re-run with --dry-run; no live order support is included.")

    order_preview = {
        "symbol": "INFY",
        "quantity": 1,
        "order_type": "LIMIT",
        "price": 1500.0,
    }
    print("DRY RUN ONLY - no order was sent.")
    print(order_preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
