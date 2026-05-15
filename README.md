# ZTP for SONiC (Nexthop NH-4010)

Web-based Zero Touch Provisioning (ZTP) server for SONiC switches on Nexthop NH-4010 platform.

## Architecture

```
┌──────────────────────────────────────────────────────┐
│  Web UI (Vue3)  :9000  →  FastAPI Backend (DB)       │
│                                                      │
│  🚀 Deploy to Disk  →  Static Files  :9777          │
│     /var/www/ztp/ztp/NH-4010/{serial}.json           │
│     /var/www/ztp/configs/{serial}_db.json            │
│     /etc/dhcp/dhcpd.conf  (host{} blocks)            │
└──────────────────────────────────────────────────────┘
         ▲
         │ DHCP Option 67
         │
    ┌────┴────┐
    │ SONiC   │
    │ Switch  │ → HTTP GET ztp/NH-4010/{serial}.json
    └─────────┘
```

## Features

- **Device Management**: MAC/Serial, role, mgmt IP, location, SNMP location per device
- **Image Management**: Upload or path-based, auto MD5 checksum
- **Config Generator**: SONiC config_db.json with `{{variable}}` template substitution
- **DHCP Configuration**: Full dhcpd.conf generation with per-device `host{}` blocks, `next-server`, `broadcast`
- **Deploy to Disk**: One-click sync DB → static files for real switch consumption
- **Pre-flight Check**: DHCP status, config syntax, file accessibility, ZTP endpoints
- **ZTP JSON Preview**: Full 4-section SONiC ZTP JSON (connectivity, firmware, SNMP, configdb)

## Quick Start

```bash
# Install dependencies
pip install fastapi uvicorn

# Run
cd ztp_web_tool
python3 app.py
# → http://localhost:9000
```

## Deploy to Production

1. Configure devices, images, configs via Web UI
2. Click **🚀 部署到服务器** to write static files + dhcpd.conf
3. Ensure `ztp-http.service` is running on port 9777
4. Start DHCP server: `sudo systemctl start isc-dhcp-server`

## Files

| File | Purpose |
|------|---------|
| `app.py` | FastAPI backend (all endpoints) |
| `static/index.html` | Vue3 SPA frontend |

## SONiC ZTP JSON Format

```json
{
  "ztp": {
    "01-connectivity-check": { "plugin": "connectivity-check", "ping-hosts": ["192.168.100.174"] },
    "02-image-upgrade":     { "plugin": "firmware", "install": { "url": "..." } },
    "03-snmp-config":       { "plugin": "snmp", "community-ro": ["public"] },
    "04-basic-config":      { "plugin": "configdb-json", "url": { "source": "..._db.json" } }
  }
}
```

## Supported Platforms

- Server: Ubuntu 22.04 / 24.04
- Switch: Nexthop NH-4010 (SONiC NOS)
- Protocol: DHCPv4 Option 67 + HTTP
