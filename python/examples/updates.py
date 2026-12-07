"""Check with: uv run python examples/updates.py; install explicitly with --apply."""

import argparse

from volt_sdk import Operation, ProgressEvent, Volt


def progress(sample: ProgressEvent) -> None:
    percent = f"{sample.percent}%" if sample.percent is not None else "unknown"
    print(sample.type, sample.phase or "", percent)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check or apply a desktop/CLI package update")
    parser.add_argument(
        "--apply", action="store_true", help="Install; closes Volt's desktop/service"
    )
    args = parser.parse_args()
    with Volt() as volt:
        if not args.apply:
            check = volt.updates.check()
            print("Update available:", check.update_available, check.version)
            return
        outcome = volt.updates.apply(on_progress=progress)
        if isinstance(outcome, Operation):
            print("Operation:", outcome.id)
            final = volt.updates.wait(outcome)
            print(final.phase, final.error)
        else:
            print("Already current:", outcome.current_version)


if __name__ == "__main__":
    main()
