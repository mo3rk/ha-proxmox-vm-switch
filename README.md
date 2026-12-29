# Proxmox VM Switch for Home Assistant

A lightweight custom Home Assistant integration (installable via HACS / Community Marketplace) that exposes Proxmox VE QEMU virtual machines as native Home Assistant `switch` entities.

## Features

- **Graceful shutdown by default:** Turning a switch **Off** calls `POST /api2/json/nodes/{node}/qemu/{vmid}/status/shutdown` (ACPI / QEMU Guest Agent). Turning it **On** calls `.../status/start`.
- **Optional Force Stop:** Each VM also provides a diagnostic **Force Stop** button entity (`.../status/stop`), **disabled by default** to prevent accidental hard power-offs.
- **Live state polling:** Polls `GET /api2/json/nodes/{node}/qemu/{vmid}/status/current` so Home Assistant always reflects the real VM state, with telemetry attributes (`vm_status`, `qmpstatus`, `uptime`, `cpu_pct`, `mem_used_mib`, `mem_max_mib`).
- **Least-privilege API tokens:** Supports both automatic VM discovery and manual `node` + `vmid` entry when your Proxmox API token is strictly scoped to a single `/vms/{vmid}` path.
- **Zero extra dependencies:** Uses Home Assistant's built-in `aiohttp` session; no companion agent on the Proxmox host is required.
- **IP-migration friendly:** Supports Home Assistant's **Reconfigure** flow (update Proxmox host/IP, port, SSL, or token without losing switches or automations) and uses IP-independent device identifiers.

## Installation (HACS / Custom Repository)

1. Open **HACS** (Community Marketplace) in Home Assistant.
2. Open the menu (`⋮`) → **Custom repositories**.
3. Add this repository URL with category **Integration**.
4. Install **Proxmox VM Switch** and restart Home Assistant.
5. Go to **Settings → Devices & Services → Add Integration → Proxmox VM Switch**.

## Creating a Least-Privilege Proxmox API Token

Run on your Proxmox node (replace `100` with your VMID):

```bash
# 1. Create a dedicated role with only VM audit + power permissions
pveum role add HA_VM_Switch -privs "VM.Audit VM.PowerMgmt"

# 2. Create a dedicated user (no shell/password login needed)
pveum user add ha-vm-switch@pve --comment "Home Assistant VM Switch"

# 3. Create an API token with privilege separation enabled (default)
pveum user token add ha-vm-switch@pve homeassistant --privsep 1

# 4. Grant access ONLY to the specific VM (e.g. VM 100)
pveum aclmod /vms/100 -user ha-vm-switch@pve -role HA_VM_Switch
pveum aclmod /vms/100 -token 'ha-vm-switch@pve!homeassistant' -role HA_VM_Switch
```

> **Tip:** To enable automatic VM discovery in the setup UI instead of entering node + VMID manually, also grant `Sys.Audit` on `/nodes` (or simply keep it strictly scoped to `/vms/100` and enter the node name & VMID when prompted).

## Example Home Assistant Automations

### Turn off VM when pressing a Bedtime / Goodnight button
```yaml
alias: Goodnight - Shut down NAS VM
triggers:
  - trigger: state
    entity_id: input_button.goodnight
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.nas_vm
```

### Turn on VM automatically in the morning
```yaml
alias: Morning - Start NAS VM
triggers:
  - trigger: time
    at: "08:00:00"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.nas_vm
```

## License

MIT
