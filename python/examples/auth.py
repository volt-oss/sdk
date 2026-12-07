"""Run with: uv run python examples/auth.py <username>"""

import argparse
from getpass import getpass

from volt_sdk import Volt


def main() -> None:
    parser = argparse.ArgumentParser(description="Log in to the shared Volt session")
    parser.add_argument("username")
    args = parser.parse_args()
    password = getpass("Volt password: ")
    with Volt() as volt:
        state = volt.login(args.username, password)
        print(state.status)


if __name__ == "__main__":
    main()
