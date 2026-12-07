"""Run with: uv run python examples/run_script.py <account-id> <file.luau>"""

import argparse
from pathlib import Path

from volt_sdk import Volt


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch an account and send it a script")
    parser.add_argument("account_id")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    with Volt(timeout=60) as volt:
        volt.launch(accounts=[args.account_id], wait=True)
        delivery = volt.run_file(args.file, accounts=[args.account_id])
        for result in delivery.results:
            print(result.client_id, result.status)  # Sent confirms delivery.


if __name__ == "__main__":
    main()
