import asyncio
import inspect

import pytest

from volt_sdk import AsyncVolt, PartialFailureError, Volt, VoltError, VoltTimeoutError


def test_async_construction_and_context_entry_are_passive(async_cli):
    client = async_cli.client()
    assert async_cli.commands == []

    async def scenario():
        async with client:
            assert async_cli.commands == []
        await client.close()

    async_cli.run_async(scenario())


def test_async_status_accounts_clients_share_sync_models(async_cli):
    async def scenario():
        async with async_cli.client() as client:
            assert (await client.status()).service.state == "stopped"
            async_cli.reply(async_cli.load("accounts"))
            account = (await client.accounts.list())[0]
            assert account.user_id == "18446744073709551614"
            async_cli.reply(async_cli.load("clients"))
            clients = await client.clients.list()
            assert clients[1].username is None

    async_cli.run_async(scenario())


def test_async_password_and_script_use_utf8_stdin(async_cli):
    async def scenario():
        async with async_cli.client() as client:
            async_cli.reply(async_cli.load("auth"))
            assert (await client.login("--user", "  fixture ♥ password  ")).status == "signed_in"
            assert bytes.fromhex(async_cli.record()["stdin"]) == "  fixture ♥ password  \n".encode()
            assert async_cli.record()["arguments"][-2:] == ["--username=--user", "--password-stdin"]
            async_cli.reply(async_cli.load("batch"))
            result = await client.run("print('♥')", clients=["--client", "--client"])
            assert result.results[0].status == "sent"
            assert bytes.fromhex(async_cli.record()["stdin"]) == "print('♥')".encode()
            assert async_cli.record()["arguments"][2:] == ["run", "--stdin", "--client=--client"]

    async_cli.run_async(scenario())


def test_async_partial_failure_keeps_typed_results(async_cli):
    payload = async_cli.load("batch")
    payload.update(ok=False, error={"code": "PARTIAL_FAILURE", "message": "Some failed"})
    payload["data"]["results"].append(
        {
            "success": False,
            "accountId": "missing",
            "error": {"code": "ACCOUNT_NOT_FOUND", "message": "Missing"},
        }
    )
    async_cli.reply(payload, exit_code=6)

    async def checked():
        async with async_cli.client() as client:
            with pytest.raises(PartialFailureError) as caught:
                await client.run("print(1)", accounts=["saved", "missing"])
        assert caught.value.results[0].success is True
        assert caught.value.results[1].error.code == "ACCOUNT_NOT_FOUND"
        assert caught.value.data == payload["data"]

    async_cli.run_async(checked())


def test_concurrent_requests_leave_event_loop_responsive(async_cli):
    async_cli.reply(async_cli.load("status"), delay=0.15)

    async def scenario():
        async with async_cli.client() as client:
            first = asyncio.create_task(client.status())
            second = asyncio.create_task(client.status())
            await async_cli.wait_started()
            assert not first.done() and not second.done()
            ticks = 0
            while not first.done() or not second.done():
                await asyncio.sleep(0.01)
                ticks += 1
            assert ticks >= 3
            assert (await first).version == (await second).version

    async_cli.run_async(scenario())


def test_cancelling_one_request_does_not_close_client_or_other_request(async_cli):
    async_cli.reply(async_cli.load("status"), delay=0.15)

    async def scenario():
        async with async_cli.client() as client:
            first = asyncio.create_task(client.status())
            second = asyncio.create_task(client.status())
            await async_cli.wait_started()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert (await second).version == "1.2.3"
            assert all(child.returncode is not None for child in async_cli.children)

    async_cli.run_async(scenario())


def test_process_timeout_reaps_async_child(async_cli):
    async_cli.reply(async_cli.load("status"), delay=30)

    async def scenario():
        async with async_cli.client(process_timeout=0.1) as client:
            with pytest.raises(VoltTimeoutError) as caught:
                await client.status()
            assert caught.value.code == "PROCESS_TIMEOUT"
            assert async_cli.children[0].returncode is not None

    async_cli.run_async(scenario())


def test_client_close_reaps_pending_request_and_is_idempotent(async_cli):
    async_cli.reply(async_cli.load("status"), delay=30)

    async def scenario():
        client = async_cli.client()
        operation = asyncio.create_task(client.status())
        await async_cli.wait_started()
        await client.close()
        await client.close()
        with pytest.raises(VoltError) as caught:
            await operation
        assert caught.value.code == "CLIENT_CLOSED"
        with pytest.raises(VoltError, match="closed"):
            await client.accounts.list()

    async_cli.run_async(scenario())


@pytest.mark.parametrize(
    "resource",
    [
        "",
        "accounts",
        "accounts.config",
        "clients",
        "settings",
        "logs",
        "files",
        "roblox",
        "service",
        "updates",
    ],
)
def test_async_public_parameters_match_synchronous_api(resource):
    sync, asynchronous = Volt(), AsyncVolt()
    for part in resource.split(".") if resource else []:
        sync, asynchronous = getattr(sync, part), getattr(asynchronous, part)
    names = {
        name for name in dir(sync) if not name.startswith("_") and callable(getattr(sync, name))
    }
    async_names = {
        name
        for name in dir(asynchronous)
        if not name.startswith("_") and callable(getattr(asynchronous, name))
    }
    assert async_names == names
    for name in names:
        left, right = (
            inspect.signature(getattr(sync, name)),
            inspect.signature(getattr(asynchronous, name)),
        )
        assert [(p.name, p.kind, p.default) for p in left.parameters.values()] == [
            (p.name, p.kind, p.default) for p in right.parameters.values()
        ]
        assert inspect.iscoroutinefunction(getattr(asynchronous, name)) is (
            name not in {"events", "follow"}
        )
