"""Unit tests for the Proxmox VE API client."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock

try:
    import aiohttp  # noqa: F401
except ModuleNotFoundError:
    aiohttp_stub = types.ModuleType("aiohttp")

    class _ClientError(Exception):
        pass

    class _ClientTimeout:
        def __init__(self, total=None):
            self.total = total

    aiohttp_stub.ClientError = _ClientError
    aiohttp_stub.ClientTimeout = _ClientTimeout
    aiohttp_stub.ClientSession = object
    sys.modules["aiohttp"] = aiohttp_stub

# Load const.py and api.py directly without requiring Home Assistant installed locally
PKG_DIR = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "proxmox_vm_switch"
)

pkg = types.ModuleType("custom_components.proxmox_vm_switch")
pkg.__path__ = [str(PKG_DIR)]
sys.modules["custom_components"] = types.ModuleType("custom_components")
sys.modules["custom_components.proxmox_vm_switch"] = pkg

for mod_name in ("const", "api"):
    spec = importlib.util.spec_from_file_location(
        f"custom_components.proxmox_vm_switch.{mod_name}",
        PKG_DIR / f"{mod_name}.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

from custom_components.proxmox_vm_switch.api import (  # noqa: E402
    ProxmoxApiClient,
    ProxmoxApiError,
    ProxmoxAuthError,
    ProxmoxConnectionError,
)


class _FakeResponse:
    def __init__(self, status: int, json_data=None, text_data: str = "") -> None:
        self.status = status
        self._json_data = json_data
        self._text_data = text_data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self, content_type=None):
        return self._json_data

    async def text(self):
        return self._text_data


class TestProxmoxApiClient(unittest.TestCase):
    def _make_client(self, responses):
        session = MagicMock()
        calls = []

        def fake_request(method, url, headers=None, ssl=None, timeout=None):
            calls.append((method, url, headers, ssl))
            return responses.pop(0)

        session.request.side_effect = fake_request
        client = ProxmoxApiClient(
            session=session,
            host="192.0.2.10",
            port=8006,
            token_id="ha-vm-switch@pve!ha",
            token_secret="secret-uuid",
            verify_ssl=False,
        )
        return client, calls

    def test_start_shutdown_stop_and_status(self):
        responses = [
            _FakeResponse(200, {"data": {"status": "running", "name": "nas-vm", "uptime": 4200}}),
            _FakeResponse(200, {"data": "UPID:pve1:start"}),
            _FakeResponse(200, {"data": "UPID:pve1:shutdown"}),
            _FakeResponse(200, {"data": "UPID:pve1:stop"}),
        ]
        client, calls = self._make_client(responses)

        async def run():
            st = await client.async_get_vm_status("pve1", 100)
            self.assertEqual(st["status"], "running")
            self.assertEqual(await client.async_start_vm("pve1", 100), "UPID:pve1:start")
            self.assertEqual(await client.async_shutdown_vm("pve1", 100), "UPID:pve1:shutdown")
            self.assertEqual(await client.async_stop_vm("pve1", 100), "UPID:pve1:stop")

        asyncio.run(run())

        self.assertEqual(
            [(m, u) for m, u, _, _ in calls],
            [
                ("GET", "https://192.0.2.10:8006/api2/json/nodes/pve1/qemu/100/status/current"),
                ("POST", "https://192.0.2.10:8006/api2/json/nodes/pve1/qemu/100/status/start"),
                ("POST", "https://192.0.2.10:8006/api2/json/nodes/pve1/qemu/100/status/shutdown"),
                ("POST", "https://192.0.2.10:8006/api2/json/nodes/pve1/qemu/100/status/stop"),
            ],
        )
        self.assertEqual(
            calls[0][2]["Authorization"],
            "PVEAPIToken=ha-vm-switch@pve!ha=secret-uuid",
        )
        self.assertFalse(calls[0][3])

    def test_discover_vms_skips_templates(self):
        responses = [
            _FakeResponse(200, {"data": [{"node": "pve1"}]}),
            _FakeResponse(
                200,
                {
                    "data": [
                        {"vmid": 100, "name": "nas-vm", "status": "running"},
                        {"vmid": 10010, "name": "debian-template", "status": "stopped", "template": 1},
                        {"vmid": 201, "name": "app-vm", "status": "running"},
                    ]
                },
            ),
        ]
        client, _ = self._make_client(responses)
        vms = asyncio.run(client.async_get_all_vms())
        self.assertEqual([(v.node, v.vmid, v.name) for v in vms], [
            ("pve1", 100, "nas-vm"),
            ("pve1", 201, "app-vm"),
        ])

    def test_auth_error_raised_on_401_and_403(self):
        for code in (401, 403):
            client, _ = self._make_client([_FakeResponse(code, text_data="forbidden")])
            with self.assertRaises(ProxmoxAuthError):
                asyncio.run(client.async_get_version())

    def test_api_error_raised_on_500(self):
        client, _ = self._make_client([_FakeResponse(500, text_data="boom")])
        with self.assertRaises(ProxmoxApiError):
            asyncio.run(client.async_get_vm_status("pve1", 100))

    def test_connection_error_raised_on_timeout(self):
        session = MagicMock()
        session.request.side_effect = asyncio.TimeoutError()
        client = ProxmoxApiClient(session, "192.0.2.10", 8006, "u@pve!t", "s")
        with self.assertRaises(ProxmoxConnectionError):
            asyncio.run(client.async_get_version())


if __name__ == "__main__":
    unittest.main()
