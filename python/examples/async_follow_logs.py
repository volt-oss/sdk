"""Run with: uv run python examples/async_follow_logs.py <account-id>"""

import argparse
import asyncio

from volt_sdk import AsyncVolt, LogEntry


async def main(account_id: str) -> None:
    async with AsyncVolt() as volt:
        async with volt.logs.follow(account=account_id, tail=0) as stream:
            async for record in stream:
                if isinstance(record, LogEntry):
                    print(record.content)
                else:
                    print(f"[{record.type}]")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Follow account logs with AsyncVolt")
    parser.add_argument("account_id")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.account_id))
    except KeyboardInterrupt:
        pass
