# ZTP Web Tool — SONiC Zero Touch Provisioning 管理平台

> 企业级 SONiC 交换机零接触部署平台 — DHCP 配置生成、ZTP JSON 四阶段编排、config_db.json 模板渲染、镜像管理、一键部署到磁盘。

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100%2B-green)](https://fastapi.tiangolo.com)
[![Vue 3](https://img.shields.io/badge/Vue-3.x-brightgreen)](https://vuejs.org)
[![SONiC](https://img.shields.io/badge/SONiC-ZTP-orange)](https://github.com/sonic-net/SONiC)
[![License](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)

---

## 📋 目录

- [功能概述](#功能概述)
- [ZTP 工作流程](#ztp-工作流程)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [核心概念](#核心概念)
- [API 参考](#api-参考)
- [Web 界面指南](#web-界面指南)
- [部署指南](#部署指南)
- [一键部署到磁盘](#一键部署到磁盘)
- [使用示例](#使用示例)
- [数据库设计](#数据库设计)
- [项目结构](#项目结构)

---

## 功能概述

ZTP Web Tool 是一个完整的 SONiC 交换机 Zero Touch Provisioning 管理平台，提供从设备注册到自动上线的一站式解决方案。

| 功能模块 | 说明 |
|---------|------|
| **📊 仪表盘** | 系统概览、设备状态统计、最近 ZTP 日志、上线前检查 |
| **🖥 设备管理** | 注册设备（MAC/序列号）、分配角色/镜像/配置、管理 IP、机架位置 |
| **💿 镜像管理** | 上传或指定路径、自动 MD5 校验、厂商分类 |
| **📝 设备配置** | config_db.json 模板 + `{{变量}}` 替换、加载标准模板 |
| **🌐 DHCP 配置** | 子网/网关/DNS/租约 + dhcpd.conf 预览 + 静态绑定 Reservation |
| **👥 角色管理** | leaf/spine/tor 设备角色 CRUD |
| **🏢 厂商管理** | Broadcom/Mellanox/Intel/Marvell 等厂商 CRUD |
| **📜 ZTP 日志** | 四阶段部署日志（DHCP 发现→连通性→镜像→配置） |
| **🚀 一键部署** | 同步 DB → 写入磁盘文件 → 启动静态 HTTP → 重载 DHCP |
| **✅ 上线前检查** | 自动检测 DHCP 状态、HTTP 服务、镜像文件、配置 JSON 语法、ZTP 文件完整性 |
| **📡 ZTP JSON 生成** | 四阶段编排（连通性检查→镜像升级→SNMP→ConfigDB） |
| **🔧 静态 HTTP 管理** | 启动/停止/重启 Python HTTP Server（端口 9777） |

---

## ZTP 工作流程

```
┌─────────────────────────────────────────────────────────────────┐
│                    SONiC ZTP 完整流程                             │
│                                                                 │
│  1. 交换机上电                                                    │
│     │                                                           │
│     ▼                                                           │
│  2. DHCP Discover → isc-dhcp-server 响应                         │
│     │  ├── IP 地址 (fixed-address)                               │
│     │  └── Option 67: bootfile-name = ZTP JSON URL              │
│     │                                                           │
│     ▼                                                           │
│  3. 交换机下载 ZTP JSON                                          │
│     │  http://<server>:9777/ztp/NH-4010/{SERIAL}.json           │
│     │                                                           │
│     ▼                                                           │
│  4. 四阶段自动执行                                                │
│     │                                                           │
│     ├── 01-connectivity-check  → Ping ZTP 服务器                 │
│     ├── 02-image-upgrade       → 下载并安装 SONiC 镜像           │
│     ├── 03-snmp-config         → 配置 SNMP community             │
│     └── 04-basic-config        → 下载并应用 config_db.json       │
│     │                                                           │
│     ▼                                                           │
│  5. 交换机重启，配置生效 ✅                                        │
└─────────────────────────────────────────────────────────────────┘
```

**DHCP Option 67 示例：**
```
option bootfile-name "http://192.168.100.1:9777/ztp/NH-4010/NXT-LEAF-001.json";
```

**ZTP JSON 四阶段结构：**
```json
{
  "ztp": {
    "01-connectivity-check": {
      "description": "Verify network connectivity to ZTP server",
      "plugin": "connectivity-check",
      "ping-hosts": ["192.168.100.1"],
      "ignore-result": false,
      "halt-on-failure": false
    },
    "02-image-upgrade": {
      "description": "Upgrade SONiC Broadcom image",
      "plugin": "firmware",
      "install": {
        "url": "http://192.168.100.1:9777/images/sonic-broadcom.bin",
        "set-default": true,
        "skip-reboot": false
      },
      "ignore-result": false,
      "halt-on-failure": true
    },
    "03-snmp-config": {
      "description": "Configure SNMP community strings",
      "plugin": "snmp",
      "community-ro": ["public", "monitoring"],
      "snmp-location": "DataCenter-Rack01",
      "restart-agent": true,
      "ignore-result": false,
      "halt-on-failure": false
    },
    "04-basic-config": {
      "description": "Apply config_db.json",
      "plugin": "configdb-json",
      "url": {
        "source": "http://192.168.100.1:9777/configs/NXT-LEAF-001_db.json",
        "destination": "/etc/sonic/config_db.json"
      },
      "clear-config": true,
      "save-config": true,
      "ignore-result": false,
      "halt-on-failure": true
    }
  }
}
```

---

## 系统架构

```
┌──────────────────────────────────────────────────────────────┐
│                  Web 前端 (Vue 3 SPA)                          │
│  ┌────────┐ ┌────────┐ ┌────────┐ ┌──────┐ ┌─────┐ ┌─────┐ │
│  │仪表盘  │ │设备管理│ │镜像管理│ │ 配置 │ │DHCP │ │日志 │ │
│  │        │ │        │ │        │ │      │ │     │ │     │ │
│  │+预检   │ │+角色   │ │+厂商   │ │+模板 │ │+Resv│ │     │ │
│  └───┬────┘ └───┬────┘ └───┬────┘ └──┬───┘ └──┬──┘ └──┬──┘ │
└──────┼──────────┼──────────┼─────────┼───────┼───────┼──────┘
       │          │          │         │       │       │
  ┌────▼──────────▼──────────▼─────────▼───────▼───────▼──────┐
  │                FastAPI Backend (port 9000)                 │
  │  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────────┐ │
  │  │ Devices  │ │  Images  │ │  Configs │ │ DHCP Engine  │ │
  │  │   CRUD   │ │Upload+MD5│ │Template  │ │ dhcpd.conf   │ │
  │  └────┬─────┘ └────┬─────┘ └────┬─────┘ │  Generation  │ │
  │       │            │            │       └──────┬───────┘ │
  │  ┌────▼────────────▼────────────▼──────────────▼───────┐  │
  │  │              SQLite 数据库 (ztp.db)                  │  │
  │  │  devices│images│configs│roles│vendors│dhcp│logs│    │  │
  │  └─────────────────────────────────────────────────────┘  │
  │  ┌──────────────────────────────────────────────────────┐ │
  │  │           Deploy-to-Disk Engine                       │ │
  │  │  DB → /var/www/ztp/{ztp,configs,images}/*            │ │
  │  │  + systemd ztp-http.service (port 9777)              │ │
  │  │  + /etc/dhcp/dhcpd.conf 写入 + 语法检查               │ │
  │  └──────────────────────────────────────────────────────┘ │
  └───────────────────────────────────────────────────────────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
   ┌─────────┐      ┌───────────┐      ┌───────────┐
   │ Python   │      │  isc-dhcp │      │  SONiC    │
   │ HTTP:9777│      │  -server  │      │ Switches  │
   │ 静态文件  │      │           │      │           │
   └─────────┘      └───────────┘      └───────────┘
```

**技术栈：**
- 后端：Python 3.8+ / FastAPI / SQLite / isc-dhcp-server
- 前端：Vue 3 (CDN) / 原生 CSS 暗色主题
- 静态服务：Python `http.server` via systemd
- 部署目标：`/var/www/ztp/` + `/etc/dhcp/dhcpd.conf`

---

## 快速开始

### 环境要求

- Python 3.8+
- pip
- `isc-dhcp-server`（DHCP 服务）
- `dhcpd`（语法检查）

### 安装

```bash
# 1. 克隆仓库
git clone https://github.com/mncif3/ztp_for_sonic.git
cd ztp_for_sonic

# 2. 安装 Python 依赖
pip install fastapi uvicorn

# 3. 安装 DHCP 服务器（Debian/Ubuntu）
sudo apt install isc-dhcp-server

# 4. 创建必要目录
sudo mkdir -p /var/www/ztp/{ztp/NH-4010,configs,images}
sudo chown -R $(whoami):$(whoami) /var/www/ztp

# 5. 启动服务
python app.py
```

服务默认监听 `http://0.0.0.0:9000`

### 首次启动

首次启动会自动初始化数据库：
- 4 个默认厂商（Broadcom, Mellanox, Intel, Marvell）
- 3 个默认角色（leaf, spine, tor）
- 1 个示例镜像（SONiC-Nexthop 202505.22）
- 1 个标准配置模板（leaf-standard）
- 2 个示例设备
- 13 个 DHCP 默认参数

---

## 核心概念

### 设备标识

设备支持两种标识方式（二选一）：

| 标识 | 说明 | 用途 |
|------|------|------|
| **MAC 地址** | `00:1A:2B:3C:4D:01` | DHCP host 块匹配、ZTP JSON 文件名 |
| **序列号** | `NXT-LEAF-001` | ZTP JSON 文件名、config_db.json 文件名 |

如果两者都填写，优先使用序列号生成 ZTP 文件。

### 设备角色 (Role)

| 角色 | 说明 |
|------|------|
| `leaf` | 接入层交换机 |
| `spine` | 核心层交换机 |
| `tor` | 机柜顶交换机 |

角色可自定义添加/编辑/删除。

### 配置模板变量

config_db.json 支持 `{{变量}}` 模板语法：

```json
{
  "DEVICE_METADATA": {
    "localhost": {
      "hostname": "{{HOSTNAME}}",
      "docker_routing_config_mode": "unified"
    }
  },
  "MGMT_INTERFACE": {
    "eth0|{{MGMT_IP}}/24": {
      "gwaddr": "{{MGMT_GW}}"
    }
  }
}
```

**内置变量：**

| 变量 | 来源 | 示例 |
|------|------|------|
| `{{HOSTNAME}}` | 设备备注 | `leaf-sw-01` |
| `{{MGMT_IP}}` | 设备管理 IP 或自动生成 | `192.168.100.51` |
| `{{MGMT_GW}}` | DHCP 网关配置 | `192.168.100.1` |
| `{{SERIAL}}` | 设备序列号 | `NXT-LEAF-001` |
| `{{MAC}}` | 设备 MAC 地址 | `00:1A:2B:3C:4D:01` |
| `{{ROLE}}` | 设备角色 | `leaf` |

### DHCP 配置参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `subnet` | `192.168.100.0` | 管理子网 |
| `netmask` | `255.255.255.0` | 子网掩码 |
| `range_start` | `192.168.100.171` | 地址池起始 |
| `range_end` | `192.168.100.172` | 地址池结束 |
| `router` | `192.168.100.174` | 默认网关 |
| `next_server` | `192.168.100.174` | TFTP/HTTP 服务器 |
| `dns` | `8.8.8.8` | DNS 服务器 |
| `domain` | `ztp.local` | 域名 |
| `ztp_port` | `9777` | ZTP HTTP 端口 |
| `default_lease` | `600` | 默认租约（秒） |
| `max_lease` | `7200` | 最大租约（秒） |
| `dhcp_interface` | `ens3` | DHCP 监听接口 |

---

## API 参考

### 基础信息

- **Base URL:** `http://<host>:9000`
- **Content-Type:** `application/json`
- **CORS:** 已启用

---

### 1. 健康检查

#### `GET /api/health`

返回系统状态和服务器 IP。

```json
{
  "status": "ok",
  "timestamp": "2026-05-20T15:30:00",
  "ipv4": "192.168.31.187",
  "ipv6": "fe80::1",
  "http_active": true,
  "dhcp_active": true,
  "static_http_active": true
}
```

---

### 2. ZTP 状态

#### `GET /api/ztp/status`

设备状态统计。

```json
{
  "active": 2,
  "provisioning": 0,
  "error": 0,
  "total": 3
}
```

---

### 3. 设备管理

#### `GET /api/devices`

列出所有设备（含关联的镜像名和配置名）。

```json
[
  {
    "id": 1,
    "mac_address": "00:1A:2B:3C:4D:01",
    "serial_number": "NXT-LEAF-001",
    "notes": "leaf-sw-01",
    "role": "leaf",
    "image_id": 1,
    "config_id": 1,
    "status": "pending",
    "snmp_location": "DataCenter-Rack01",
    "mgmt_ip": "192.168.100.51",
    "mgmt_prefix": 24,
    "location": "Rack-A01",
    "image_name": "SONiC-Nexthop",
    "config_name": "leaf-standard"
  }
]
```

#### `POST /api/devices`

创建设备。MAC 地址和序列号至少填一个。

```json
{
  "mac_address": "00:1A:2B:3C:4D:05",
  "serial_number": "NXT-LEAF-005",
  "notes": "leaf-sw-05",
  "role": "leaf",
  "image_id": 1,
  "config_id": 1,
  "snmp_location": "DataCenter-Rack02",
  "mgmt_ip": "192.168.100.55",
  "mgmt_prefix": 24,
  "location": "Rack-B03"
}
```

#### `PUT /api/devices/{device_id}`

更新设备（部分更新，`null` 字段不更新）。

#### `DELETE /api/devices/{device_id}`

删除设备及其关联日志。

#### `POST /api/ztp/{device_id}/deploy`

模拟设备部署（写入 6 条 ZTP 日志，设备状态 → `active`）。

---

### 4. ZTP 配置生成

#### `GET /api/ztp/{device_id}/config`

生成该设备的四阶段 ZTP JSON。

#### `GET /api/configs/{device_id}/download`

生成设备专属的 `config_db.json`（完成变量替换）。

---

### 5. 镜像管理

#### `GET /api/images`

列出所有镜像。

#### `POST /api/images`

添加镜像（指定路径模式）。

```json
{
  "name": "SONiC-Nexthop",
  "version": "202505.22",
  "vendor": "Broadcom",
  "file_path": "/data/images/sonic-broadcom.bin",
  "active": true
}
```

#### `POST /api/images/upload`

上传镜像文件（`multipart/form-data`），自动计算 MD5 校验和。

| 参数 | 类型 | 说明 |
|------|------|------|
| `name` | string | 镜像名称 |
| `version` | string | 版本号 |
| `vendor` | string | 厂商（默认 Broadcom） |
| `file` | file | 镜像文件 |

#### `PUT /api/images/{image_id}` / `DELETE /api/images/{image_id}`

更新/删除镜像（删除时自动解除设备关联）。

---

### 6. 配置管理

#### `GET /api/configs`

列出所有设备配置模板。

#### `POST /api/configs`

创建配置模板。

```json
{
  "name": "spine-standard",
  "role": "spine",
  "content": "{ \"DEVICE_METADATA\": { \"localhost\": { \"hostname\": \"{{HOSTNAME}}\" } } }",
  "description": "标准 Spine config_db.json",
  "active": true
}
```

#### `PUT /api/configs/{config_id}` / `DELETE /api/configs/{config_id}`

更新/删除配置。

#### `GET /api/configs/template?role=leaf`

获取标准 config_db.json 模板（含 `{{HOSTNAME}}`, `{{MGMT_IP}}`, `{{MGMT_GW}}` 变量）。

---

### 7. DHCP 配置

#### `GET /api/dhcp/config`

获取当前 DHCP 全局配置。

#### `PUT /api/dhcp/config`

更新 DHCP 全局配置（部分更新）。

```json
{
  "subnet": "192.168.100.0",
  "router": "192.168.100.1",
  "ztp_port": "9777"
}
```

#### `GET /api/dhcp/generate`

生成完整的 `dhcpd.conf` 文件内容。

**生成逻辑：**
1. 全局配置（subnet / range / option 指令）
2. 如果存在 DHCP Reservations → 生成 `host {}` 块
3. 如果没有 Reservations → 从设备列表自动生成 `host {}` 块

**示例输出片段：**
```
# dhcpd.conf — generated by ZTP Web Tool
subnet 192.168.100.0 netmask 255.255.255.0 {
    range 192.168.100.171 192.168.100.200;
    option routers 192.168.100.174;
    next-server 192.168.100.174;
}

# Per-Device Configuration (2 devices)

# leaf-sw-01  |  SN: NXT-LEAF-001  |  Rack-A01
host leaf-sw-01 {
    hardware ethernet 00:1A:2B:3C:4D:01;
    fixed-address 192.168.100.51;
    option bootfile-name "http://192.168.100.174:9777/ztp/NH-4010/NXT-LEAF-001.json";
}
```

---

### 8. DHCP Reservations

#### `GET /api/dhcp/reservations`

列出所有保留地址。

#### `POST /api/dhcp/reservations`

添加保留地址。

```json
{
  "mac_address": "AA:BB:CC:DD:EE:FF",
  "duid": null,
  "ip_address": "192.168.100.200",
  "hostname": "spine-01",
  "ztp_url": null
}
```

`ztp_url` 为空时，自动生成默认 URL。

#### `PUT /api/dhcp/reservations/{rid}` / `DELETE /api/dhcp/reservations/{rid}`

更新/删除保留地址。

---

### 9. 角色管理

#### `GET /api/roles` / `POST /api/roles` / `PUT /api/roles/{rid}` / `DELETE /api/roles/{rid}`

角色 CRUD。

```json
{
  "name": "border",
  "description": "边界路由器"
}
```

---

### 10. 厂商管理

#### `GET /api/vendors` / `POST /api/vendors` / `PUT /api/vendors/{vid}` / `DELETE /api/vendors/{vid}`

厂商 CRUD。

---

### 11. ZTP 日志

#### `GET /api/ztp/logs?device_id=1&limit=50`

查询 ZTP 部署日志。

```json
[
  {
    "id": 1,
    "device_id": 1,
    "device_name": "leaf-sw-01",
    "event": "DHCP 发现",
    "status": "success",
    "details": "leaf-sw-01 获取到 ZTP URL",
    "created_at": "2026-05-20 15:30:00"
  }
]
```

---

### 12. 部署到磁盘

#### `POST /api/ztp/deploy-to-disk`

一键部署——同步数据库到磁盘文件。

**执行步骤：**

| 步骤 | 操作 |
|------|------|
| 1 | 创建 `/var/www/ztp/{ztp/NH-4010,configs,images}` 目录 |
| 2 | 为每个设备生成 ZTP JSON → `/var/www/ztp/ztp/NH-4010/{SERIAL}.json` |
| 3 | 为每个设备生成 config_db.json → `/var/www/ztp/configs/{SERIAL}_db.json` |
| 4 | 复制镜像文件到 `/var/www/ztp/images/` |
| 5 | 设置文件权限 644/755 |
| 6 | 写入 `/etc/dhcp/dhcpd.conf` 并验证语法（`dhcpd -t`） |
| 7 | 安装/启动 `ztp-http.service`（端口 9777） |
| 8 | 重载 `isc-dhcp-server` |

**响应：**
```json
{
  "status": "success",
  "message": "部署完成！交换机可通过 DHCP Option 67 获取 ZTP 配置",
  "results": [
    {"step": "目录创建", "status": "ok", "detail": "/var/www/ztp/ztp/NH-4010, ..."},
    {"step": "ZTP JSON 文件", "status": "ok", "detail": "已生成 2 个文件"},
    {"step": "config_db.json 文件", "status": "ok", "detail": "已生成 2 个文件"},
    {"step": "镜像文件", "status": "ok", "detail": "已复制 1 个镜像"},
    {"step": "文件权限", "status": "ok", "detail": "已设置 644/755"},
    {"step": "dhcpd.conf 语法检查", "status": "ok", "detail": "语法正确"},
    {"step": "dhcpd.conf", "status": "ok", "detail": "已写入 /etc/dhcp/dhcpd.conf"},
    {"step": "静态 HTTP 服务", "status": "ok", "detail": "ztp-http.service started → port 9777"},
    {"step": "DHCP 服务重载", "status": "ok", "detail": "isc-dhcp-server reloaded"}
  ],
  "ztp_base_url": "http://192.168.100.1:9777"
}
```

#### `GET /api/ztp/deploy-status`

查看部署状态（磁盘文件存在性检查）。

#### `POST /api/ztp/static-http/{action}`

管理静态 HTTP 服务。`action` = `start` / `stop` / `restart`。

---

### 13. 上线前检查

#### `GET /api/ztp/preflight`

自动执行 6+ 项检查：

| 检查项 | 说明 |
|--------|------|
| DHCP 服务状态 | `systemctl is-active isc-dhcp-server` |
| 静态 HTTP 服务 | `systemctl is-active ztp-http.service` |
| HTTP API 服务 | API 自身健康 |
| 镜像文件存在性 | 每个启用的镜像 → 检查文件是否存在 |
| 配置 JSON 语法 | 每个配置 → `json.loads()` 验证 |
| ZTP 文件存在性 | 每个设备 → 检查 ZTP JSON + config_db.json 是否已生成 |

**响应：**
```json
{
  "checks": [
    {"item": "DHCP 服务状态", "status": "pass", "detail": "isc-dhcp-server active"},
    {"item": "ZTP 静态 HTTP (9777)", "status": "pass", "detail": "ztp-http.service active"},
    {"item": "镜像: SONiC-Nexthop", "status": "pass", "detail": "/data/images/sonic-broadcom.bin"},
    {"item": "设备配置: leaf-standard", "status": "pass", "detail": "JSON 语法正确"},
    {"item": "ZTP 文件: leaf-sw-01", "status": "pass", "detail": "ZTP:✓ Config:✓"}
  ],
  "summary": {
    "total": 6,
    "passed": 6,
    "failed": 0,
    "warned": 0,
    "ready": true
  }
}
```

---

## Web 界面指南

### 界面布局

```
┌──────────────────────────────────────────────────────────────┐
│  ZTP Web Tool                       IPv4: 192.168.31.187    │
│  🟢HTTP 🟢静态HTTP 🟢DHCP  v3.2 | 端口 9000    IPv6: ::1   │
├──────────┬───────────────────────────────────────────────────┤
│ 侧边栏    │                                                    │
│          │  ┌─────────── 仪表盘 ───────────┐                  │
│ 📊 仪表盘 │  │ ✅2 🔄0 ❌0  系统状态统计     │                  │
│ 🖥 设备   │  │ [上线前检查] [🚀部署到服务器]  │                  │
│ 💿 镜像   │  │ 部署进度 / 磁盘部署状态        │                  │
│ 📝 配置   │  │ 最近 ZTP 日志               │                  │
│ 🌐 DHCP  │  └─────────────────────────────┘                  │
│ 👥 角色   │                                                    │
│ 🏢 厂商   │  ┌─────────── 设备管理 ───────────┐               │
│ 📜 日志   │  │ [+ 添加设备]                    │               │
│          │  │ 备注 | MAC/序列号 | 角色 | IP     │               │
│          │  │ leaf-01 | 00:1A:2B.. | leaf | ... │               │
│          │  │ [✏️] [📋ZTP] [🚀] [🗑️]          │               │
│          │  └─────────────────────────────────┘               │
│          │                                                    │
│          │  ┌─────────── DHCP 配置 ───────────┐              │
│          │  │ 子网/掩码/网关/DNS/端口/接口...   │              │
│          │  │ [📄预览 dhcpd.conf] [💾保存]     │              │
│          │  │ DHCP Reservations 表格           │              │
│          │  └─────────────────────────────────┘               │
└──────────┴───────────────────────────────────────────────────┘
```

### 侧边栏导航

| Tab | 图标 | 功能 |
|-----|------|------|
| 仪表盘 | `📊` | 系统概览 + 上线前检查 + 一键部署 |
| 设备管理 | `🖥` | 设备 CRUD + ZTP 预览 + 模拟部署 |
| 镜像管理 | `💿` | 镜像上传/路径 + MD5 自动校验 |
| 设备配置 | `📝` | config_db.json 模板 + 变量替换 |
| DHCP 配置 | `🌐` | 全局参数 + dhcpd.conf 预览 + Reservations |
| 角色管理 | `👥` | leaf/spine/tor 等角色 CRUD |
| 厂商管理 | `🏢` | Broadcom/Mellanox 等厂商 CRUD |
| ZTP 日志 | `📜` | 四阶段部署日志 |

### 镜像上传双模式

镜像管理弹窗支持两种来源：

1. **上传模式** — 选择 `.bin`/`.img`/`.iso` 文件，自动上传并生成 MD5 校验和
2. **路径模式** — 直接指定服务器上的文件路径

---

## 部署指南

### 完整部署流程

```bash
# 1. 安装系统依赖
sudo apt update
sudo apt install -y python3 python3-pip isc-dhcp-server

# 2. 克隆项目
git clone https://github.com/mncif3/ztp_for_sonic.git /opt/ztp_web_tool
cd /opt/ztp_web_tool

# 3. 安装 Python 依赖
pip install fastapi uvicorn

# 4. 创建必要目录
sudo mkdir -p /var/www/ztp/{ztp/NH-4010,configs,images}
sudo chown -R $(whoami):$(whoami) /var/www/ztp

# 5. 配置 DHCP 接口
# 编辑 /etc/default/isc-dhcp-server
# INTERFACESv4="ens3"  # 管理网络接口

# 6. 启动 Web 服务
python3 app.py
# → http://0.0.0.0:9000

# 7. 在 Web 界面完成配置后，点击「部署到服务器」
# → 自动写入 /etc/dhcp/dhcpd.conf
# → 自动启动静态 HTTP (9777)
# → 自动重载 DHCP
```

### systemd 部署

```ini
[Unit]
Description=ZTP Web Tool
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/ztp_web_tool
ExecStart=/usr/bin/python3 /opt/ztp_web_tool/app.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
```

```bash
sudo cp ztp-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ztp-web
```

### 服务端口总结

| 服务 | 端口 | 说明 |
|------|------|------|
| ZTP Web UI + API | `9000` | FastAPI 管理界面 |
| 静态 HTTP | `9777` | SONiC 交换机下载 ZTP JSON / 镜像 / 配置 |
| DHCP | `67` | isc-dhcp-server |

---

## 一键部署到磁盘

这是 ZTP Web Tool 最核心的功能——点击「🚀 部署到服务器」按钮，系统自动完成：

1. **ZTP JSON 生成** — 为每个设备生成四阶段 ZTP JSON，写入 `/var/www/ztp/ztp/NH-4010/{SERIAL}.json`
2. **config_db.json 渲染** — 对每个设备的配置模板进行变量替换（`{{HOSTNAME}}` → 实际值），写入 `/var/www/ztp/configs/{SERIAL}_db.json`
3. **镜像复制** — 将启用的镜像文件复制到 `/var/www/ztp/images/`
4. **权限设置** — 所有文件 `chmod 644`，目录 `755`
5. **dhcpd.conf 写入** — 生成完整配置文件写入 `/etc/dhcp/dhcpd.conf`，自动语法检查（`dhcpd -t`）
6. **静态 HTTP 启动** — 安装并启动 `ztp-http.service`（Python HTTP Server，端口 9777）
7. **DHCP 重载** — 重载 `isc-dhcp-server` 使新配置生效

**部署后，交换机的 DHCP Option 67 指向：**
```
http://192.168.100.1:9777/ztp/NH-4010/{SERIAL}.json
```

---

## 使用示例

### 场景 1：完整设备上线流程

```bash
# Step 1: 添加厂商
curl -X POST http://localhost:9000/api/vendors \
  -H 'Content-Type: application/json' \
  -d '{"name": "Broadcom"}'

# Step 2: 添加镜像
curl -X POST http://localhost:9000/api/images \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "SONiC-Nexthop",
    "version": "202505.22",
    "vendor": "Broadcom",
    "file_path": "/data/images/sonic-broadcom.bin"
  }'

# Step 3: 添加设备配置
curl -X POST http://localhost:9000/api/configs \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "leaf-standard",
    "role": "leaf",
    "content": "{\"DEVICE_METADATA\":{\"localhost\":{\"hostname\":\"{{HOSTNAME}}\"}}}",
    "description": "标准 Leaf 配置"
  }'

# Step 4: 添加设备
curl -X POST http://localhost:9000/api/devices \
  -H 'Content-Type: application/json' \
  -d '{
    "mac_address": "00:1A:2B:3C:4D:01",
    "serial_number": "NXT-LEAF-001",
    "notes": "leaf-sw-01",
    "role": "leaf",
    "image_id": 1,
    "config_id": 1,
    "mgmt_ip": "192.168.100.51"
  }'

# Step 5: 配置 DHCP
curl -X PUT http://localhost:9000/api/dhcp/config \
  -H 'Content-Type: application/json' \
  -d '{
    "subnet": "192.168.100.0",
    "netmask": "255.255.255.0",
    "router": "192.168.100.1",
    "next_server": "192.168.100.1",
    "ztp_port": "9777"
  }'

# Step 6: 一键部署到磁盘
curl -X POST http://localhost:9000/api/ztp/deploy-to-disk
```

### 场景 2：生成 dhcpd.conf 预览

```bash
curl http://localhost:9000/api/dhcp/generate | jq -r '.dhcpd_conf'
```

### 场景 3：模拟设备部署

```bash
curl -X POST http://localhost:9000/api/ztp/1/deploy

# 查看部署日志
curl http://localhost:9000/api/ztp/logs?device_id=1
```

### 场景 4：查看 ZTP JSON 配置

```bash
curl http://localhost:9000/api/ztp/1/config | jq
```

---

## 数据库设计

### ER 图

```
┌─────────────┐     ┌──────────────────────┐
│   vendors   │     │       devices        │
├─────────────┤     ├──────────────────────┤
│ id (PK)     │     │ id (PK)              │
│ name        │     │ mac_address           │
└─────────────┘     │ serial_number         │
                    │ notes                 │
┌─────────────┐     │ role                  │
│    roles    │     │ image_id (FK→images)  │
├─────────────┤     │ config_id (FK→configs)│
│ id (PK)     │     │ status                │
│ name        │     │ snmp_location         │
│ description │     │ mgmt_ip               │
└─────────────┘     │ mgmt_prefix           │
                    │ location              │
┌─────────────┐     │ last_seen             │
│   images    │     │ created_at            │
├─────────────┤     │ updated_at            │
│ id (PK)     │     └───────────┬───────────┘
│ name        │                 │
│ version     │     ┌───────────▼───────────┐
│ vendor      │     │      ztp_logs         │
│ file_path   │     ├───────────────────────┤
│ checksum    │     │ id (PK)               │
│ active      │     │ device_id (FK)        │
│ created_at  │     │ event                 │
└─────────────┘     │ status                │
                    │ details               │
┌─────────────┐     │ created_at            │
│   configs   │     └───────────────────────┘
├─────────────┤
│ id (PK)     │     ┌───────────────────────┐
│ name        │     │    dhcp_config        │
│ role        │     ├───────────────────────┤
│ content     │     │ id (PK)               │
│ description │     │ key (UNIQUE)          │
│ active      │     │ value                 │
│ created_at  │     └───────────────────────┘
└─────────────┘
                    ┌───────────────────────┐
                    │  dhcp_reservations    │
                    ├───────────────────────┤
                    │ id (PK)               │
                    │ mac_address           │
                    │ duid                  │
                    │ ip_address            │
                    │ hostname              │
                    │ ztp_url               │
                    │ created_at            │
                    └───────────────────────┘
```

### 表结构说明

| 表名 | 用途 |
|------|------|
| `devices` | 设备注册信息（MAC/序列号/角色/镜像/配置/状态） |
| `images` | 镜像管理（名称/版本/厂商/路径/校验和） |
| `configs` | 设备配置模板（config_db.json + `{{变量}}`） |
| `ztp_logs` | ZTP 四阶段部署日志 |
| `roles` | 设备角色定义 |
| `vendors` | 芯片厂商列表 |
| `dhcp_config` | DHCP 全局配置参数（key-value） |
| `dhcp_reservations` | DHCP 静态绑定 Reservation |

---

## 项目结构

```
ztp_for_sonic/
├── app.py                    # FastAPI 后端 (670 行)
│   ├── 数据库层               # SQLite + 8 张表 + 自动初始化
│   ├── 设备 CRUD              # MAC/序列号/角色/状态/SNMP/管理IP
│   ├── 镜像管理               # 上传(MD5自动) + 路径 + 厂商
│   ├── 配置管理               # JSON 模板 + {{变量}} 替换
│   ├── DHCP 引擎              # dhcpd.conf 生成 + host{} 块
│   ├── DHCP Reservations      # MAC/DUID 静态绑定
│   ├── ZTP JSON 生成器        # 四阶段编排
│   ├── Deploy-to-Disk 引擎    # DB → 磁盘文件 + systemd 服务
│   ├── 上线前检查             # 6+ 项自动检测
│   ├── 静态 HTTP 管理         # ztp-http.service (9777)
│   ├── 角色/厂商管理          # CRUD
│   └── 健康检查               # IPv4/IPv6 + 服务状态
├── static/
│   └── index.html            # Vue 3 单页应用 (459 行)
│       ├── 仪表盘             # 状态统计 + 预检 + 部署 + 日志
│       ├── 设备管理           # CRUD + ZTP预览 + 模拟部署
│       ├── 镜像管理           # 上传/路径 双模式
│       ├── 设备配置           # JSON 编辑器 + 模板加载
│       ├── DHCP 配置          # 全局参数 + dhcpd.conf 预览
│       ├── DHCP Reservations  # 静态绑定 CRUD
│       ├── 角色管理           # CRUD
│       ├── 厂商管理           # CRUD
│       ├── ZTP 日志           # 15 秒自动刷新
│       └── 暗色主题 UI        # 原生 CSS 暗色方案
├── .gitignore
└── README.md
```

**总代码量：** 1,129 行

---

## 相关项目

- **[config_for_sonic](https://github.com/mncif3/config_for_sonic)** — gNMI 管理工具，Web 界面化 gNMI Get/Set/Subscribe
- **[sonic_config_gen_web_tool](https://github.com/mncif3/sonic_config_gen_web_tool)** — SONiC 配置生成平台，模板化 ConfigDB + Excel 批量管理
- **[tacacs-plus-web](https://github.com/mncif3/tacacs-plus-web)** — TACACS+ AAA 服务器 Web 管理
- **[SONiC ZTP 设计文档](https://feishu.cn/docx/LBPaduomQoKxHYxGzEfch05Hnzm)** — 飞书云文档

---

## License

MIT License

---

## 贡献

欢迎提交 Issue 和 Pull Request。

---

**最后更新：** 2026-05-20

---

*📝 本文档由 AI 辅助生成*
*生成模型：DeepSeek V4 Pro*
