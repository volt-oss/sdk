"""Run with: uv run python examples/events.py"""

from volt_sdk import SnapshotEvent, Volt


def main() -> None:
    with Volt() as volt, volt.events() as stream:
        for event in stream:
            if isinstance(event, SnapshotEvent):
                print(f"Snapshot: {len(event.accounts)} accounts, {len(event.clients)} clients")
            elif event.type == "refresh":
                print("Discard cached state; a fresh snapshot follows")
            else:
                print(event.type)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
