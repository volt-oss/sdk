# Volt SDK

Official libraries for using the Volt CLI from your applications.

Each SDK wraps the installed CLI and shares authentication, accounts, settings,
and service state with the Volt desktop app. Install the desktop package first;
it includes the CLI.

## Libraries

| Language | Package | Documentation |
| --- | --- | --- |
| Python 3.11+ | `volt-cli-sdk` | [Python SDK](python/README.md) |
| Rust 1.85+ | `volt-cli-sdk` | [Rust SDK](rust/README.md) |

Python provides synchronous and async clients. Rust provides a Tokio-based async
client covering the same CLI workflows.
Each release includes the Python wheel and source archive, plus a Rust `.crate`
source archive. Published releases are available on PyPI and crates.io.
See the language READMEs for installation and usage.

## Repository structure

```text
python/
  README.md
  pyproject.toml
  uv.lock
  src/volt_sdk/
  tests/
  examples/
rust/
  README.md
  Cargo.toml
  Cargo.lock
  src/
  tests/
  examples/
```

Each language owns its package, source, tests, examples, and development tooling
in a separate top-level directory. Additional language SDKs will live alongside
the existing packages as they are implemented. The repository root holds shared
metadata and the SDK overview.

Python and Rust share the repository's release version. Each library has its own
development tooling and test suite.

Licensed under the [MIT license](LICENSE).
