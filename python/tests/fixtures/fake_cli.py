"""Controlled CLI process for portable subprocess tests; never invokes Volt."""

import json
import os
import sys
import time
from pathlib import Path


def main() -> int:
    configuration = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    record = {
        "arguments": sys.argv[2:],
        "cwd": os.getcwd(),
        "stdin": sys.stdin.buffer.read().hex(),
        "pid": os.getpid(),
    }
    Path(configuration["record"]).write_text(json.dumps(record), encoding="utf-8")
    sys.stderr.buffer.write(bytes.fromhex(configuration["stderr"]))
    sys.stderr.buffer.flush()
    time.sleep(configuration["delay"])
    for step in configuration.get("steps", []):
        time.sleep(step["delay"])
        writer = sys.stdout.buffer if step["channel"] == "stdout" else sys.stderr.buffer
        writer.write(bytes.fromhex(step["data"]))
        writer.flush()
    sys.stdout.buffer.write(bytes.fromhex(configuration["stdout"]))
    sys.stdout.buffer.flush()
    return configuration["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
