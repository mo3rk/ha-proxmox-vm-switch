"""Async Proxmox VE API client for Proxmox VM Switch."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import API_TIMEOUT_SECONDS


class ProxmoxApiError(Exception):
    """Base error for Proxmox VE API failures."""


class ProxmoxAuthError(ProxmoxApiError):
    """Raised when authentication or token permissions fail (401/403)."""


class ProxmoxConnectionError(ProxmoxApiError):
    """Raised when the Proxmox VE host cannot be reached."""


@dataclass
class ProxmoxVmInfo:
    """Basic metadata for a QEMU VM discovered on a node."""

    node: str
    vmid: int
    name: str
    status: str = "unknown"


class ProxmoxApiClient:
    """Lightweight async client for the Proxmox VE REST API using API tokens."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        token_id: str,
        token_secret: str,
        verify_ssl: bool = False,
    ) -> None:
        self._session = session
        self._base_url = f"https://{host}:{port}/api2/json"
        self._headers = {
            "Authorization": f"PVEAPIToken={token_id}={token_secret}",
            "Accept": "application/json",
        }
        self._verify_ssl = verify_ssl

    async def _request(self, method: str, path: str) -> Any:
        url = f"{self._base_url}{path}"
        timeout = aiohttp.ClientTimeout(total=API_TIMEOUT_SECONDS)
        try:
            async with self._session.request(
                method,
                url,
                headers=self._headers,
                ssl=self._verify_ssl,
                timeout=timeout,
            ) as response:
                if response.status in (401, 403):
                    text = await response.text()
                    raise ProxmoxAuthError(
                        f"Proxmox API authentication/permission error ({response.status}): {text}"
                    )
                if response.status >= 400:
                    text = await response.text()
                    raise ProxmoxApiError(
                        f"Proxmox API HTTP {response.status} for {method} {path}: {text}"
                    )
                payload = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise ProxmoxConnectionError(
                f"Unable to reach Proxmox API at {url}: {err}"
            ) from err

        if not isinstance(payload, dict) or "data" not in payload:
            raise ProxmoxApiError(f"Unexpected Proxmox API response for {path}")
        return payload["data"]

    async def async_get_version(self) -> dict[str, Any]:
        """Fetch Proxmox VE version (validates connectivity and token auth)."""
        data = await self._request("GET", "/version")
        return data if isinstance(data, dict) else {}

    async def async_get_nodes(self) -> list[str]:
        """Return online node names visible to this API token."""
        data = await self._request("GET", "/nodes")
        if not isinstance(data, list):
            return []
        return [
            str(item["node"])
            for item in data
            if isinstance(item, dict) and item.get("node")
        ]

    async def async_get_node_vms(self, node: str) -> list[ProxmoxVmInfo]:
        """Return QEMU VMs on a specific node visible to this API token."""
        data = await self._request("GET", f"/nodes/{node}/qemu")
        if not isinstance(data, list):
            return []
        vms: list[ProxmoxVmInfo] = []
        for item in data:
            if not isinstance(item, dict) or "vmid" not in item:
                continue
            if item.get("template"):
                continue
            vmid = int(item["vmid"])
            name = str(item.get("name") or f"VM {vmid}")
            status = str(item.get("status") or "unknown")
            vms.append(ProxmoxVmInfo(node=node, vmid=vmid, name=name, status=status))
        vms.sort(key=lambda v: v.vmid)
        return vms

    async def async_get_all_vms(self) -> list[ProxmoxVmInfo]:
        """Discover all QEMU VMs visible across accessible nodes."""
        nodes = await self.async_get_nodes()
        all_vms: list[ProxmoxVmInfo] = []
        for node in nodes:
            try:
                all_vms.extend(await self.async_get_node_vms(node))
            except ProxmoxAuthError:
                continue
        return all_vms

    async def async_get_vm_status(self, node: str, vmid: int) -> dict[str, Any]:
        """Get current status of a QEMU VM."""
        data = await self._request("GET", f"/nodes/{node}/qemu/{vmid}/status/current")
        if not isinstance(data, dict):
            raise ProxmoxApiError(f"Unexpected status payload for {node}/{vmid}")
        return data

    async def async_start_vm(self, node: str, vmid: int) -> str:
        """Start a QEMU VM. Returns the Proxmox UPID task string."""
        data = await self._request("POST", f"/nodes/{node}/qemu/{vmid}/status/start")
        return str(data)

    async def async_shutdown_vm(self, node: str, vmid: int) -> str:
        """Gracefully shut down a QEMU VM (ACPI / QEMU guest agent)."""
        data = await self._request("POST", f"/nodes/{node}/qemu/{vmid}/status/shutdown")
        return str(data)

    async def async_stop_vm(self, node: str, vmid: int) -> str:
        """Hard stop a QEMU VM (immediate power-off)."""
        data = await self._request("POST", f"/nodes/{node}/qemu/{vmid}/status/stop")
        return str(data)
