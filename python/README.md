# Volt Python SDK

The official Python wrapper for the Volt CLI, with synchronous and async clients.
Requires Python 3.11+ and an installed Volt CLI. No runtime Python dependencies.

The [SDK repository](https://github.com/volt-oss/sdk) provides an overview of the
available language packages.

## Install

Install from PyPI:

```console
python -m pip install volt-cli-sdk
```

For development, install from the `python/` directory of a checkout:

```console
python -m pip install .
```

Install the Volt desktop package separately; it includes the CLI. The SDK uses
`volt` on PATH, or the executable supplied to `Volt(executable=...)` or
`AsyncVolt(executable=...)`.

## Quickstart

```python
from volt_sdk import Volt

with Volt() as volt:
    status = volt.status()
    print(status.version, status.service.state)

    for account in volt.accounts.list():
        print(account.id, account.connection_status)
```

Construction and context entry are passive. `status()` and `service.status()`
do not start the service. Account and client commands may start it. The SDK
shares the desktop's authentication, accounts, and settings. Closing a client
releases its CLI children and leaves the shared service and games running.

Results are typed snapshots with snake_case attributes. IDs are strings, paths
are `pathlib.Path` objects, and unavailable values remain `None`.

## Async usage

```python
import asyncio

from volt_sdk import AsyncVolt


async def main() -> None:
    async with AsyncVolt() as volt:
        status, service = await asyncio.gather(volt.status(), volt.service.status())
        print(status.version, service.state)


asyncio.run(main())
```

`AsyncVolt` has the same resources, arguments, models, and exceptions as `Volt`.
Await commands and `close()`. The subscription factories `events()` and
`logs.follow(...)` return `AsyncStream` directly; use `async with` and `async for`.
Use each client within one event loop. Windows requires a subprocess-capable
event loop, as provided by the standard `asyncio.run()`.

## Common workflows

```python
from volt_sdk import Volt

with Volt(timeout=60) as volt:
    volt.launch(accounts=["account-id"], place_id="123456", wait=True)
    delivery = volt.run("print('Hello')", accounts=["account-id"])
    print(delivery.results[0].status)
    volt.settings.set("enableMultiInstance", True)
```

Choose one of `accounts=[...]`, `clients=[...]`, or `all=True` for run and stop.
Launch accepts accounts or `all=True`; an empty selection is an error.
`run()` sends source through stdin; `run_file(path, ...)` reads a script through
the CLI. Delivery confirms submission, not script completion or return values.
Launch with `wait=True` waits for connection. A timeout does not undo an
accepted launch.

Use `volt.stop(accounts=["account-id"], wait=True)` before cleanup or maintenance.
This requires a CLI/service version that supports `stop --wait`. It waits for the
selected processes to exit and their Volt connections to clear, with the CLI
`timeout` bounding each target. `AsyncVolt` supports the same option. A timeout
does not undo termination. Other Roblox processes can still block maintenance.

| Resource | Methods |
| --- | --- |
| Client | `status`, `login`, `logout`, `whoami`, `launch`, `relaunch`, `wait`, `run`, `run_file`, `stop`, `events` |
| `accounts` | `list`, `get`, `import_data`, `import_file`, `check`, `set`, `remove` |
| `accounts.config` | `get`, `set`, `import_data`, `import_file`, `export`, `export_file` |
| `clients` | `list`, `get` |
| `settings` | `list`, `get`, `set`, `import_data`, `import_file`, `export`, `export_file`, `reset` |
| `logs` | `list`, `follow` |
| `files` | `status`, `install`, `uninstall`, `restore` |
| `roblox` | `status`, `install`, `use`, `launch` |
| `service` | `status`, `start`, `stop` |
| `updates` | `check`, `apply`, `status`, `cancel`, `rollback`, `wait` |

`login(username, password)` sends the password through stdin. Settings and
account configuration use native Python JSON values and patch individual fields.
Configuration exports redact secrets unless `include_secrets=True` is explicit.
Settings reset requires `confirm=True`. Platform support and domain validation
come from the installed CLI.

## Streams and progress

```python
from volt_sdk import LogEntry, Volt

with Volt() as volt, volt.logs.follow(account="account-id", tail=0) as stream:
    for record in stream:
        if isinstance(record, LogEntry):
            print(record.content)
        else:
            print(record.type)
```

Use a context manager when leaving a stream early. Streams retain refresh,
truncation, and stopping notifications; unfamiliar records become `UnknownEvent`.
`events()` provides public state snapshots and change notifications.

Installation methods and `updates.apply()` accept `on_progress(sample)` with
typed `ProgressEvent` values. Async methods accept ordinary or async callbacks
and await them in order. Keep ordinary callbacks brief to avoid blocking the
event loop.

`updates.check()` checks without installing. `apply()` targets `"app"` by
default, or `"files"`, `"roblox"`, or `"all"`. An app update closes the desktop
and stops its service. For a returned app `Operation`, use `updates.wait()` and
inspect its phase and error; a successful status read can describe a failed
operation. Saved operation snapshots retain the helper needed while the CLI is
being replaced.

## Timeouts and errors

`timeout` controls the CLI request limit in seconds. `process_timeout` optionally
bounds each CLI child; streams are indefinite when it is unset. The SDK never
replays a command automatically. Submitted service work can continue after a
request is interrupted.

Cancelling an async task reaps its CLI child before propagating
`asyncio.CancelledError`. Interrupted installations attempt cancellation after
observing a valid active operation ID, with a cleanup request bounded to six
seconds. Before an ID is observed the outcome may be unknown. Cancelling
`updates.wait()` or reaching its polling timeout leaves the operation running.
Cleanup can extend the time taken to propagate cancellation or a deadline.

CLI and runtime failures inherit from `VoltError`, with `code`, `message`, `data`,
`result`, `exit_code`, and diagnostic `stderr`. Recognized failure state is also
available as a typed `result`; original public `data` is preserved. Batch actions
return `BatchResult`, including single-target actions. `PartialFailureError`
retains successful and failed target results in `results`.

Local argument validation raises `TypeError` or `ValueError` before starting the CLI.

## Examples

- [Authentication](https://github.com/volt-oss/sdk/blob/main/python/examples/auth.py)
- [Accounts](https://github.com/volt-oss/sdk/blob/main/python/examples/accounts.py) and [clients](https://github.com/volt-oss/sdk/blob/main/python/examples/clients.py)
- [Launch and run](https://github.com/volt-oss/sdk/blob/main/python/examples/run_script.py)
- [Settings](https://github.com/volt-oss/sdk/blob/main/python/examples/settings.py)
- [Log streaming](https://github.com/volt-oss/sdk/blob/main/python/examples/follow_logs.py) and [events](https://github.com/volt-oss/sdk/blob/main/python/examples/events.py)
- [Updates](https://github.com/volt-oss/sdk/blob/main/python/examples/updates.py)
- Async [status](https://github.com/volt-oss/sdk/blob/main/python/examples/async_status.py), [logs](https://github.com/volt-oss/sdk/blob/main/python/examples/async_follow_logs.py),
  and [updates](https://github.com/volt-oss/sdk/blob/main/python/examples/async_updates.py)

## Development

Run these commands from the `python/` directory:

```console
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
uv build
```

Tests use synthetic data and real child processes acting as the CLI. Set
`VOLT_SDK_TEST_EXECUTABLE` to opt into passive status checks against an installed
CLI. Package builds contain the SDK source, typing marker, and public metadata;
the source archive also includes tests and examples.
