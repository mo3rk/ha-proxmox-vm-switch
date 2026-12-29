"""Config flow for Proxmox VM Switch."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import (
    ProxmoxApiClient,
    ProxmoxApiError,
    ProxmoxAuthError,
    ProxmoxConnectionError,
    ProxmoxVmInfo,
)
from .const import (
    CONF_HOST,
    CONF_NODE,
    CONF_PORT,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN_ID,
    CONF_TOKEN_SECRET,
    CONF_VERIFY_SSL,
    CONF_VMID,
    CONF_VMS,
    CONF_VM_NAME,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _encode_vm_choice(vm: ProxmoxVmInfo) -> str:
    return f"{vm.node}|{vm.vmid}|{vm.name}"


def _decode_vm_choice(value: str) -> dict[str, Any]:
    node, vmid_str, name = value.split("|", 2)
    return {CONF_NODE: node, CONF_VMID: int(vmid_str), CONF_VM_NAME: name}


class ProxmoxVmSwitchConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Proxmox VM Switch."""

    VERSION = 1

    def __init__(self) -> None:
        self._conn_data: dict[str, Any] = {}
        self._discovered_vms: list[ProxmoxVmInfo] = []

    def _build_client(self, data: dict[str, Any]) -> ProxmoxApiClient:
        session = async_get_clientsession(
            self.hass,
            verify_ssl=data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
        )
        return ProxmoxApiClient(
            session=session,
            host=data[CONF_HOST],
            port=data.get(CONF_PORT, DEFAULT_PORT),
            token_id=data[CONF_TOKEN_ID],
            token_secret=data[CONF_TOKEN_SECRET],
            verify_ssl=data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 1: Collect Proxmox host and API token credentials."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            token_id = user_input[CONF_TOKEN_ID].strip()
            token_secret = user_input[CONF_TOKEN_SECRET].strip()
            conn_data = {
                CONF_HOST: host,
                CONF_PORT: int(user_input[CONF_PORT]),
                CONF_VERIFY_SSL: bool(user_input[CONF_VERIFY_SSL]),
                CONF_TOKEN_ID: token_id,
                CONF_TOKEN_SECRET: token_secret,
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
            }

            client = self._build_client(conn_data)
            try:
                await client.async_get_version()
            except ProxmoxAuthError:
                errors["base"] = "invalid_auth"
            except ProxmoxConnectionError:
                errors["base"] = "cannot_connect"
            except ProxmoxApiError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error connecting to Proxmox VE")
                errors["base"] = "unknown"
            else:
                self._conn_data = conn_data
                # Attempt VM discovery; least-privilege tokens scoped solely to /vms/{vmid}
                # may not list /nodes, in which case we fall back cleanly to manual VM entry.
                try:
                    self._discovered_vms = await client.async_get_all_vms()
                except ProxmoxApiError:
                    self._discovered_vms = []

                if self._discovered_vms:
                    return await self.async_step_select_vms()
                return await self.async_step_manual_vm()

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
                vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): bool,
                vol.Required(CONF_TOKEN_ID): str,
                vol.Required(CONF_TOKEN_SECRET): str,
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_select_vms(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2a: Select one or more discovered QEMU VMs."""
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = user_input.get(CONF_VMS, [])
            if not selected:
                errors["base"] = "no_vms_selected"
            else:
                vms = [_decode_vm_choice(item) for item in selected]
                return self._create_proxmox_entry(vms)

        options = [
            SelectOptionDict(
                value=_encode_vm_choice(vm),
                label=f"{vm.name} (ID {vm.vmid} on {vm.node} — {vm.status})",
            )
            for vm in self._discovered_vms
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_VMS): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="select_vms", data_schema=schema, errors=errors
        )

    async def async_step_manual_vm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Step 2b: Manual node + VMID entry for strictly VM-scoped tokens."""
        errors: dict[str, str] = {}

        if user_input is not None:
            node = user_input[CONF_NODE].strip()
            vmid = int(user_input[CONF_VMID])
            custom_name = user_input.get(CONF_VM_NAME, "").strip()

            client = self._build_client(self._conn_data)
            try:
                status = await client.async_get_vm_status(node, vmid)
            except ProxmoxAuthError:
                errors["base"] = "invalid_auth"
            except ProxmoxConnectionError:
                errors["base"] = "cannot_connect"
            except ProxmoxApiError:
                errors["base"] = "vm_not_found"
            else:
                vm_name = custom_name or str(status.get("name") or f"VM {vmid}")
                vms = [{CONF_NODE: node, CONF_VMID: vmid, CONF_VM_NAME: vm_name}]
                return self._create_proxmox_entry(vms)

        schema = vol.Schema(
            {
                vol.Required(CONF_NODE): str,
                vol.Required(CONF_VMID): vol.All(
                    vol.Coerce(int), vol.Range(min=100, max=999999999)
                ),
                vol.Optional(CONF_VM_NAME, default=""): str,
            }
        )
        return self.async_show_form(
            step_id="manual_vm", data_schema=schema, errors=errors
        )

    def _create_proxmox_entry(self, vms: list[dict[str, Any]]) -> FlowResult:
        host = self._conn_data[CONF_HOST]
        title = f"Proxmox ({host})"
        data = {**self._conn_data, CONF_VMS: vms}
        return self.async_create_entry(title=title, data=data)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Allow updating Proxmox host/IP, port, SSL, or token without recreating entities."""
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        assert entry is not None

        if user_input is not None:
            new_host = user_input[CONF_HOST].strip()
            updated_data = {
                **entry.data,
                CONF_HOST: new_host,
                CONF_PORT: int(user_input[CONF_PORT]),
                CONF_VERIFY_SSL: bool(user_input[CONF_VERIFY_SSL]),
                CONF_TOKEN_ID: user_input[CONF_TOKEN_ID].strip(),
                CONF_TOKEN_SECRET: user_input[CONF_TOKEN_SECRET].strip(),
            }
            client = self._build_client(updated_data)
            try:
                await client.async_get_version()
            except ProxmoxAuthError:
                errors["base"] = "invalid_auth"
            except (ProxmoxConnectionError, ProxmoxApiError):
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Proxmox VE reconfigure")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    title=f"Proxmox ({new_host})",
                    data=updated_data,
                    reason="reconfigure_successful",
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=entry.data.get(CONF_HOST, "")): str,
                vol.Optional(
                    CONF_PORT, default=entry.data.get(CONF_PORT, DEFAULT_PORT)
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                vol.Optional(
                    CONF_VERIFY_SSL,
                    default=entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                ): bool,
                vol.Required(
                    CONF_TOKEN_ID, default=entry.data.get(CONF_TOKEN_ID, "")
                ): str,
                vol.Required(
                    CONF_TOKEN_SECRET, default=entry.data.get(CONF_TOKEN_SECRET, "")
                ): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> ProxmoxVmSwitchOptionsFlow:
        """Return the options flow handler."""
        return ProxmoxVmSwitchOptionsFlow(config_entry)


class ProxmoxVmSwitchOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow to adjust polling interval or managed VMs."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage polling interval and VM list."""
        errors: dict[str, str] = {}
        current_interval = self._config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self._config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )
        current_vms: list[dict[str, Any]] = self._config_entry.options.get(
            CONF_VMS, self._config_entry.data.get(CONF_VMS, [])
        )

        session = async_get_clientsession(
            self.hass,
            verify_ssl=self._config_entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
        )
        client = ProxmoxApiClient(
            session=session,
            host=self._config_entry.data[CONF_HOST],
            port=self._config_entry.data.get(CONF_PORT, DEFAULT_PORT),
            token_id=self._config_entry.data[CONF_TOKEN_ID],
            token_secret=self._config_entry.data[CONF_TOKEN_SECRET],
            verify_ssl=self._config_entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
        )

        discovered: list[ProxmoxVmInfo] = []
        try:
            discovered = await client.async_get_all_vms()
        except ProxmoxApiError:
            discovered = []

        if user_input is not None:
            new_interval = int(user_input[CONF_SCAN_INTERVAL])
            if CONF_VMS in user_input:
                selected = user_input[CONF_VMS]
                if not selected:
                    errors["base"] = "no_vms_selected"
                else:
                    new_vms = [_decode_vm_choice(item) for item in selected]
                    return self.async_create_entry(
                        title="",
                        data={CONF_SCAN_INTERVAL: new_interval, CONF_VMS: new_vms},
                    )
            else:
                return self.async_create_entry(
                    title="",
                    data={CONF_SCAN_INTERVAL: new_interval, CONF_VMS: current_vms},
                )

        schema_fields: dict[Any, Any] = {
            vol.Optional(CONF_SCAN_INTERVAL, default=current_interval): vol.All(
                vol.Coerce(int),
                vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
            )
        }

        if discovered:
            options = [
                SelectOptionDict(
                    value=_encode_vm_choice(vm),
                    label=f"{vm.name} (ID {vm.vmid} on {vm.node} — {vm.status})",
                )
                for vm in discovered
            ]
            current_keys = {
                (str(vm[CONF_NODE]), int(vm[CONF_VMID])) for vm in current_vms
            }
            default_selected = [
                _encode_vm_choice(vm)
                for vm in discovered
                if (vm.node, vm.vmid) in current_keys
            ]
            schema_fields[vol.Required(CONF_VMS, default=default_selected)] = (
                SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                )
            )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_fields),
            errors=errors,
        )
