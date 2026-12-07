"""Run with: uv run python examples/status.py"""

from volt_sdk import Volt


def main() -> None:
    with Volt() as volt:
        status = volt.status()
        print(f"Volt {status.version} ({status.channel})")
        print(f"Service: {status.service.state}")
        print(f"Login: {status.login.status} (cached)")
        count = status.client_count
        print(f"Clients: {count if count is not None else 'unknown'}")


if __name__ == "__main__":
    main()
