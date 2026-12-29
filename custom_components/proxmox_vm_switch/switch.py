"""Switch platform for Proxmox VM Switch."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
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
from .coordinator import ProxmoxVmCoordinator, vm_key


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one switch entity per configured Proxmox QEMU VM."""
    coordinator: ProxmoxVmCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = [
        ProxmoxVmSwitch(coordinator, entry, vm)
        for vm in coordinator.vms
    ]
    async_add_entities(entities)


class ProxmoxVmSwitch(CoordinatorEntity[ProxmoxVmCoordinator], SwitchEntity):
    """Switch entity that starts and gracefully shuts down a Proxmox QEMU VM."""

    _attr_device_class = SwitchDeviceClass.SWITCH
    _attr_has_entity_name = True
    _attr_name = None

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
        self._key = vm_key(self._node, self._vmid)
        self._host = str(entry.data[CONF_HOST])

        self._attr_unique_id = f"{entry.entry_id}_{self._node}_{self._vmid}_power"
        self._attr_icon = "mdi:server"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{self._node}_{self._vmid}")},
            name=self._vm_name,
            manufacturer="Proxmox VE",
            model=f"QEMU VM {self._vmid} ({self._node})",
        )

    @property
    def _vm_data(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        return self.coordinator.data.get(self._key, {})

    @property
    def is_on(self) -> bool:
        """Return True if the Proxmox VM is currently running."""
        return self._vm_data.get("status") == "running"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose useful VM telemetry as state attributes."""
        data = self._vm_data
        attrs: dict[str, Any] = {
            "node": self._node,
            "vmid": self._vmid,
            "vm_status": data.get("status", "unknown"),
        }
        if "qmpstatus" in data:
            attrs["qmpstatus"] = data["qmpstatus"]
        if "uptime" in data:
            attrs["uptime"] = data["uptime"]
        if "cpu" in data:
            attrs["cpu_pct"] = round(float(data["cpu"]) * 100, 1)
        if "mem" in data and "maxmem" in data and data["maxmem"]:
            attrs["mem_used_mib"] = round(int(data["mem"]) / (1024 * 1024))
            attrs["mem_max_mib"] = round(int(data["maxmem"]) / (1024 * 1024))
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start the Proxmox VM."""
        try:
            await self.coordinator.client.async_start_vm(self._node, self._vmid)
        except ProxmoxApiError as err:
            raise HomeAssistantError(
                f"Failed to start Proxmox VM {self._node}/{self._vmid}: {err}"
            ) from err
        await self._async_refresh_after_action()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Gracefully shut down the Proxmox VM (ACPI / QEMU Guest Agent)."""
        try:
            await self.coordinator.client.async_shutdown_vm(self._node, self._vmid)
        except ProxmoxApiError as err:
            raise HomeAssistantError(
                f"Failed to shut down Proxmox VM {self._node}/{self._vmid}: {err}"
            ) from err
        await self._async_refresh_after_action()

    async def _async_refresh_after_action(self) -> None:
        """Wait briefly so Proxmox reflects the state change, then refresh."""
        await asyncio.sleep(TRANSITION_POLL_DELAY)
        await self.coordinator.async_request_refresh()
