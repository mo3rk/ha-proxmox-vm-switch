"""Constants for the Proxmox VM Switch integration."""

from __future__ import annotations

DOMAIN = "proxmox_vm_switch"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_VERIFY_SSL = "verify_ssl"
CONF_TOKEN_ID = "token_id"
CONF_TOKEN_SECRET = "token_secret"
CONF_NODE = "node"
CONF_VMS = "vms"
CONF_VMID = "vmid"
CONF_VM_NAME = "name"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_PORT = 8006
DEFAULT_VERIFY_SSL = False
DEFAULT_SCAN_INTERVAL = 30
MIN_SCAN_INTERVAL = 5
MAX_SCAN_INTERVAL = 3600

# Fast poll interval right after a start/shutdown command so UI reflects changes quickly
TRANSITION_POLL_DELAY = 3
API_TIMEOUT_SECONDS = 15

PLATFORMS: list[str] = ["switch", "button"]
