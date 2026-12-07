"""Check with: uv run python examples/async_updates.py; apply explicitly with --apply."""

import argparse
import asyncio

from volt_sdk import AsyncVolt, Operation, ProgressEvent


async def progress(sample: ProgressEvent) -> None:
    percent = f"{sample.percent}%" if sample.percent is not None else "unknown"
    print(sample.type, sample.phase or "", percent)


async def main(apply: bool) -> None:
    async with AsyncVolt() as volt:
        if not apply:
            check = await volt.updates.check()
            print("Update available:", check.update_available, check.version)
            return
        outcome = await volt.updates.apply(on_progress=progress)
        if isinstance(outcome, Operation):
            print("Operation:", outcome.id)
            final = await volt.updates.wait(outcome)
            print(final.phase, final.error)
        else:
            print("Already current:", outcome.current_version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check or apply a package update with AsyncVolt")
    parser.add_argument(
        "--apply", action="store_true", help="Install; closes Volt's desktop/service"
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(args.apply))
    except KeyboardInterrupt:
        pass
