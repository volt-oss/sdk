"""Run with: uv run python examples/accounts.py [account-id]"""

import argparse

from volt_sdk import Volt


def main() -> None:
    parser = argparse.ArgumentParser(description="Read saved Volt accounts")
    parser.add_argument("account_id", nargs="?", help="Read this exact account ID")
    args = parser.parse_args()
    with Volt() as volt:
        accounts = [volt.accounts.get(args.account_id)] if args.account_id else volt.accounts.list()
        for account in accounts:
            print(account.id, account.username, account.connection_status)


if __name__ == "__main__":
    main()
