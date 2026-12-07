from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from volt_sdk import AsyncVolt, Volt
from volt_sdk import _process as process_module

FIXTURES = Path(__file__).parent / "fixtures"


class FakeCli:
    """Swap only the launch prefix; child I/O and lifecycle are real."""

    def __init__(self, tmp_path, monkeypatch, *, asynchronous=False):
        self.configuration = tmp_path / "response.json"
        self.record_path = tmp_path / "request.json"
        self.commands = []
        self.children = []
        self.started = threading.Event()
        self.responses = []
        self.asynchronous = asynchronous
        self.clients = []
        native_popen = subprocess.Popen
        native_async_spawn = asyncio.create_subprocess_exec

        def snapshot(command):
            self.commands.append(command)
            path = tmp_path / f"response-{len(self.commands)}.json"
            path.write_bytes(
                self.responses.pop(0) if self.responses else self.configuration.read_bytes()
            )
            return path

        def spawn(command, **options):
            path = snapshot(command)
            child = native_popen(
                [
                    sys.executable,
                    "-I",
                    str(FIXTURES / "fake_cli.py"),
                    str(path),
                    *command[1:],
                ],
                **options,
            )
            self.children.append(child)
            self.started.set()
            return child

        async def async_spawn(*command, **options):
            path = snapshot(list(command))
            child = await native_async_spawn(
                sys.executable,
                "-I",
                str(FIXTURES / "fake_cli.py"),
                str(path),
                *command[1:],
                **options,
            )
            self.children.append(child)
            self.started.set()
            return child

        if asynchronous:
            monkeypatch.setattr(asyncio, "create_subprocess_exec", async_spawn)
        else:
            monkeypatch.setattr(process_module, "Popen", spawn)
        self.reply(self.load("status"))

    def load(self, name):
        return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))

    def reply(self, envelope, **options):
        self.raw(json.dumps(envelope, ensure_ascii=False).encode("utf-8"), **options)

    def raw(self, stdout, *, exit_code=0, stderr="", delay=0, steps=None):
        self.configuration.write_text(
            json.dumps(
                {
                    "stdout": stdout.hex(),
                    "stderr": stderr.encode("utf-8").hex(),
                    "exit_code": exit_code,
                    "delay": delay,
                    "record": str(self.record_path),
                    "steps": [
                        {"channel": channel, "data": data.hex(), "delay": delay}
                        for channel, data, delay in (steps or [])
                    ],
                }
            ),
            encoding="utf-8",
        )

    def reply_sequence(self, envelopes):
        self.responses = []
        for envelope in envelopes:
            self.reply(envelope)
            self.responses.append(self.configuration.read_bytes())

    def client(self, **options):
        configuration = {"executable": Path(sys.executable), "process_timeout": 5.0}
        configuration.update(options)
        client = AsyncVolt(**configuration) if self.asynchronous else Volt(**configuration)
        self.clients.append(client)
        return client

    def run_async(self, coroutine):
        async def scope():
            try:
                return await coroutine
            finally:
                await asyncio.gather(*(client.close() for client in self.clients))
                await asyncio.sleep(0)
                assert all(child.returncode is not None for child in self.children)
                pending = [
                    task.get_name()
                    for task in asyncio.all_tasks()
                    if task.get_name().startswith("volt-") and not task.done()
                ]
                assert not pending, pending

        return asyncio.run(scope(), debug=True)

    async def wait_started(self):
        async with asyncio.timeout(5):
            while not self.started.is_set():
                await asyncio.sleep(0.005)

    def record(self):
        return json.loads(self.record_path.read_text(encoding="utf-8"))


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    fixture = FakeCli(tmp_path, monkeypatch)
    yield fixture
    for child in fixture.children:
        if child.poll() is None:
            child.kill()
        child.wait()


@pytest.fixture
def async_cli(tmp_path, monkeypatch):
    return FakeCli(tmp_path, monkeypatch, asynchronous=True)
