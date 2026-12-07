"""Run with: uv run python examples/async_status.py (passive status reads only)."""

import asyncio

from volt_sdk import AsyncVolt


async def main() -> None:
    async with AsyncVolt() as volt:
        status, service = await asyncio.gather(volt.status(), volt.service.status())
        print("Volt:", status.version)
        print("Service:", service.state)
        print("Login:", status.login.status)


if __name__ == "__main__":
    asyncio.run(main())
