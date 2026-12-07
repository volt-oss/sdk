# Volt SDK

Official libraries for using the Volt CLI from your applications.

Each SDK wraps the installed CLI and shares authentication, accounts, settings,
and service state with the Volt desktop app. Install the desktop package first;
it includes the CLI.

## Libraries

| Language | Package | Documentation |
| --- | --- | --- |
| Python 3.11+ | `volt-sdk` | [Python SDK](python/README.md) |

The Python SDK provides synchronous and async clients. Install it from the
repository root with:

```console
python -m pip install ./python
```

## Repository structure

```text
python/
  README.md
  pyproject.toml
  uv.lock
  src/volt_sdk/
  tests/
  examples/
```

Each language owns its package, source, tests, examples, and development tooling
in a separate top-level directory. Additional language SDKs will live alongside
`python/` as they are implemented. The repository root holds shared metadata and
the SDK overview.

For Python usage and development commands, see the [Python README](python/README.md).
