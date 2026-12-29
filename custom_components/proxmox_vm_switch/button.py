"""Optional force-stop button platform for Proxmox VM Switch."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ProxmoxApiError
from .const import (
    CONF_HOST,
    CONF_NODE,
    CONF_VMID,
    CONF_VM_NAME,
    DOMAIN,
    TRANSITION_POLL_DELAY,
)
from .coordinator import ProxmoxVmCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up optional hard-stop button entities (disabled by default)."""
    coordinator: ProxmoxVmCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        ProxmoxVmForceStopButton(coordinator, entry, vm)
        for vm in coordinator.vms
    ]
    async_add_entities(entities)


class ProxmoxVmForceStopButton(CoordinatorEntity[ProxmoxVmCoordinator], ButtonEntity):
    """Explicit hard-stop button for a Proxmox VM (disabled by default)."""

    _attr_has_entity_name = True
    _attr_name = "Force Stop"
    _attr_icon = "mdi:power-plug-off"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: ProxmoxVmCoordinator,
        entry: ConfigEntry,
        vm_config: dict[str, Any],
    ) -> None:
        super().__init__(coordinator)
        self._node = str(vm_config[CONF_NODE])
        self._vmid = int(vm_config[CONF_VMID])
        self._vm_name = str(vm_config.get(CONF_VM_NAME) or f"VM {self._vmid}")
        self._host = str(entry.data[CONF_HOST])

        self._attr_unique_id = f"{entry.entry_id}_{self._node}_{self._vmid}_force_stop"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{self._node}_{self._vmid}")},
            name=self._vm_name,
            manufacturer="Proxmox VE",
            model=f"QEMU VM {self._vmid} ({self._node})",
        )

    async def async_press(self) -> None:
        """Immediately power off the Proxmox VM (non-graceful)."""
        try:
            await self.coordinator.client.async_stop_vm(self._node, self._vmid)
        except ProxmoxApiError as err:
            raise HomeAssistantError(
                f"Failed to force-stop Proxmox VM {self._node}/{self._vmid}: {err}"
            ) from err
        await asyncio.sleep(TRANSITION_POLL_DELAY)
        await self.coordinator.async_request_refresh()
