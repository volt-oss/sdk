"""Run with: uv run python examples/settings.py enableMultiInstance [--value true]"""

import argparse
import json

from volt_sdk import Volt


def main() -> None:
    parser = argparse.ArgumentParser(description="Read or patch one shared client setting")
    parser.add_argument("key")
    parser.add_argument("--value", help="New value encoded as JSON; omit to read")
    args = parser.parse_args()
    with Volt() as volt:
        if args.value is None:
            print(volt.settings.get(args.key))
        else:
            changes = volt.settings.set(args.key, json.loads(args.value))
            print("Changed:", changes.changed_keys)
            print("Relaunch recommended:", changes.relaunch_recommended_keys)


if __name__ == "__main__":
    main()
