"""DataUpdateCoordinator for Proxmox VM Switch."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import ProxmoxApiClient, ProxmoxApiError, ProxmoxAuthError
from .const import CONF_NODE, CONF_VMID, DOMAIN

_LOGGER = logging.getLogger(__name__)


def vm_key(node: str, vmid: int) -> str:
    """Return stable dictionary key for a node + VMID pair."""
    return f"{node}:{vmid}"


class ProxmoxVmCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Poll real-time status for all configured Proxmox QEMU VMs."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: ProxmoxApiClient,
        vms: list[dict[str, Any]],
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self.vms = vms

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        for vm in self.vms:
            node = str(vm[CONF_NODE])
            vmid = int(vm[CONF_VMID])
            try:
                status = await self.client.async_get_vm_status(node, vmid)
            except ProxmoxAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except ProxmoxApiError as err:
                raise UpdateFailed(
                    f"Failed to fetch status for {node}/{vmid}: {err}"
                ) from err
            results[vm_key(node, vmid)] = status
        return results
