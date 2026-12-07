"""Opt-in passive test against a real CLI; never starts a service."""

import asyncio
import os

import pytest

from volt_sdk import AsyncVolt, Volt


@pytest.mark.integration
def test_installed_cli_status_is_passive(tmp_path, monkeypatch):
    executable = os.environ.get("VOLT_SDK_TEST_EXECUTABLE")
    if not executable:
        pytest.skip("Set VOLT_SDK_TEST_EXECUTABLE to enable the installed CLI smoke test")
    profile = tmp_path / "profile ♥"
    monkeypatch.setenv("VOLT_HOME", str(profile))
    monkeypatch.setenv("VOLT_ROBLOX_VERSIONS", str(tmp_path / "versions"))
    with Volt(executable=executable, timeout=2, process_timeout=10) as volt:
        status = volt.status()
        service = volt.service.status()
    assert status.version
    assert status.paths.data == profile
    assert status.service.state == "stopped"
    assert status.client_count is None
    assert service.state == "stopped"
    assert service.info is None
    assert not profile.exists()


@pytest.mark.integration
def test_installed_async_cli_status_is_passive(tmp_path, monkeypatch):
    executable = os.environ.get("VOLT_SDK_TEST_EXECUTABLE")
    if not executable:
        pytest.skip("Set VOLT_SDK_TEST_EXECUTABLE to enable the installed CLI smoke test")
    profile = tmp_path / "async profile ♥"
    monkeypatch.setenv("VOLT_HOME", str(profile))
    monkeypatch.setenv("VOLT_ROBLOX_VERSIONS", str(tmp_path / "versions"))

    async def scenario():
        async with AsyncVolt(executable=executable, timeout=2, process_timeout=10) as volt:
            status, service = await asyncio.gather(volt.status(), volt.service.status())
        assert status.version
        assert status.paths.data == profile
        assert status.service.state == "stopped"
        assert status.client_count is None
        assert service.state == "stopped"
        assert service.info is None

    asyncio.run(scenario(), debug=True)
    assert not profile.exists()
