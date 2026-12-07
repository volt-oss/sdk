"""Run with: uv run python examples/follow_logs.py <account-id>"""

import argparse

from volt_sdk import LogEntry, Volt


def main() -> None:
    parser = argparse.ArgumentParser(description="Follow a saved account's script output")
    parser.add_argument("account_id")
    args = parser.parse_args()
    with Volt() as volt, volt.logs.follow(account=args.account_id, tail=0) as stream:
        for record in stream:
            if isinstance(record, LogEntry):
                print(record.content)
            else:
                print(f"[{record.type}]")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
