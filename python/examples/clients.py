"""Run with: uv run python examples/clients.py"""

from volt_sdk import Volt


def main() -> None:
    with Volt() as volt:
        for client in volt.clients.list():
            print(client.id, client.username or "unknown", client.state)


if __name__ == "__main__":
    main()
