#!/usr/bin/env python3
"""ZTP Web Tool Backend v3.2 — Deploy-to-Disk + Static HTTP Server"""
import sqlite3, json, os, hashlib, socket, subprocess, shutil, stat
from datetime import datetime
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException, Query, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
from pathlib import Path

app = FastAPI(title="ZTP Web Tool", version="3.2")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

BASE = Path(__file__).resolve().parent
DB_PATH = str(BASE / "ztp.db")
IMAGE_DIR = str(BASE / "data" / "images")
CONFIG_DIR = str(BASE / "data" / "configs"); os.makedirs(CONFIG_DIR, exist_ok=True)
os.makedirs(IMAGE_DIR, exist_ok=True)

# ── Deploy-to-Disk paths ──
SERVE_ROOT = Path("/var/www/ztp")
ZTP_JSON_DIR = SERVE_ROOT / "ztp" / "NH-4010"
CONFIGS_DIR  = SERVE_ROOT / "configs"
IMAGES_DIR   = SERVE_ROOT / "images"
DHCP_CONF    = Path("/etc/dhcp/dhcpd.conf")
HTTP_SERVICE = "ztp-http.service"
STATIC_HTTP_PORT = 9777

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH); conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA foreign_keys=ON")
    try: yield conn; conn.commit()
    except: conn.rollback(); raise
    finally: conn.close()

def rd(r): return dict(r) if r else None
def now(): return datetime.now().isoformat()

def get_local_ips():
    ipv4, ipv6 = "N/A", "N/A"
    try: s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(("8.8.8.8",80)); ipv4=s.getsockname()[0]; s.close()
    except: pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET6):
            a=info[4][0]
            if not a.startswith("fe80"): ipv6=a.split("%")[0]; break
    except: pass
    return ipv4, ipv6

def check_dhcp_status():
    try:
        r = subprocess.run(["systemctl","is-active","isc-dhcp-server"],capture_output=True,text=True,timeout=3)
        return r.stdout.strip() == "active"
    except: return False

def check_http_static_status():
    try:
        r = subprocess.run(["systemctl","is-active",HTTP_SERVICE],capture_output=True,text=True,timeout=3)
        return r.stdout.strip() == "active"
    except: return False

def md5_file(fp):
    if not os.path.exists(fp): return ""
    h=hashlib.md5()
    with open(fp,"rb") as f:
        while c:=f.read(8192): h.update(c)
    return h.hexdigest()

# ── Config DB Template ──
CONFIGDB_TEMPLATE = {
    "MGMT_VRF_CONFIG": {"vrf_global": {"mgmtVrfEnabled": "true"}},
    "DEVICE_METADATA": {"localhost": {"hostname": "{{HOSTNAME}}","docker_routing_config_mode": "unified","frr_mgmt_framework_config": "true"}},
    "MGMT_PORT": {"eth0": {"admin_status": "up","alias": "Management Port 1","autoneg": "on","description": "Management interface"}},
    "MGMT_INTERFACE": {"eth0|{{MGMT_IP}}/24": {"gwaddr": "{{MGMT_GW}}"}}
}

def init_db():
    with get_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS devices (id INTEGER PRIMARY KEY AUTOINCREMENT, mac_address TEXT, serial_number TEXT, notes TEXT DEFAULT '', role TEXT DEFAULT 'leaf', image_id INTEGER, config_id INTEGER, status TEXT DEFAULT 'pending', snmp_location TEXT DEFAULT 'DataCenter', mgmt_ip TEXT DEFAULT '', mgmt_prefix INTEGER DEFAULT 24, location TEXT DEFAULT '', last_seen TEXT, created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now')));
            CREATE TABLE IF NOT EXISTS images (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, version TEXT NOT NULL, vendor TEXT DEFAULT 'Broadcom', file_path TEXT, checksum TEXT, active BOOLEAN DEFAULT 1, created_at TEXT DEFAULT (datetime('now')));
            CREATE TABLE IF NOT EXISTS configs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, role TEXT NOT NULL, content TEXT, description TEXT, active BOOLEAN DEFAULT 1, created_at TEXT DEFAULT (datetime('now')));
            CREATE TABLE IF NOT EXISTS ztp_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id INTEGER, event TEXT NOT NULL, status TEXT DEFAULT 'pending', details TEXT, created_at TEXT DEFAULT (datetime('now')));
            CREATE TABLE IF NOT EXISTS roles (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS vendors (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL);
            CREATE TABLE IF NOT EXISTS dhcp_config (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE NOT NULL, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS dhcp_reservations (id INTEGER PRIMARY KEY AUTOINCREMENT, mac_address TEXT, duid TEXT, ip_address TEXT, hostname TEXT, ztp_url TEXT, created_at TEXT DEFAULT (datetime('now')));
        """)
    with get_db() as db:
        if db.execute("SELECT COUNT(*) FROM vendors").fetchone()[0]==0:
            for v in ["Broadcom","Mellanox","Intel","Marvell"]: db.execute("INSERT INTO vendors (name) VALUES (?)",(v,))
        if db.execute("SELECT COUNT(*) FROM roles").fetchone()[0]==0:
            for r,d in [("leaf","接入层"),("spine","核心层"),("tor","机柜顶")]: db.execute("INSERT INTO roles (name,description) VALUES (?,?)",(r,d))
        if db.execute("SELECT COUNT(*) FROM images").fetchone()[0]==0:
            db.execute("INSERT INTO images (name,version,vendor,file_path,checksum) VALUES (?,?,?,?,?)",("SONiC-Nexthop","202505.22","Broadcom","/data/images/sonic-broadcom-xgs-nexthop-202505.22.bin",""))
        if db.execute("SELECT COUNT(*) FROM configs").fetchone()[0]==0:
            db.execute("INSERT INTO configs (name,role,content,description) VALUES (?,?,?,?)",("leaf-standard","leaf",json.dumps(CONFIGDB_TEMPLATE,indent=2),"标准 Leaf config_db.json"))
        if db.execute("SELECT COUNT(*) FROM devices").fetchone()[0]==0:
            db.execute("INSERT INTO devices (mac_address,serial_number,notes,role,image_id,config_id,status,location) VALUES (?,?,?,?,?,?,?,?)",("00:1A:2B:3C:4D:01","NXT-LEAF-001","leaf-sw-01","leaf",1,1,"pending","Rack-A01"))
            db.execute("INSERT INTO devices (mac_address,serial_number,notes,role,image_id,config_id,status,location,snmp_location) VALUES (?,?,?,?,?,?,?,?,?)",(None,"NH-FSJ25250011","NH-FSJ25250011","spine",1,1,"active","Rack-B03","DataCenter-Rack01"))
        if db.execute("SELECT COUNT(*) FROM dhcp_config").fetchone()[0]==0:
            for k,v in [("subnet","192.168.100.0"),("netmask","255.255.255.0"),("range_start","192.168.100.171"),("range_end","192.168.100.172"),("router","192.168.100.174"),("next_server","192.168.100.174"),("broadcast","192.168.100.255"),("dns","8.8.8.8"),("domain","ztp.local"),("ztp_port","9777"),("default_lease","600"),("max_lease","7200"),("dhcp_interface","ens3")]: db.execute("INSERT INTO dhcp_config (key,value) VALUES (?,?)",(k,v))

@app.on_event("startup")
def startup(): init_db()

# ── Models ──
class DeviceCreate(BaseModel):
    mac_address:Optional[str]=None; serial_number:Optional[str]=None
    notes:str=""; role:str="leaf"; image_id:Optional[int]=None; config_id:Optional[int]=None
    snmp_location:str="DataCenter"; mgmt_ip:str=""; mgmt_prefix:int=24; location:str=""
class DeviceUpdate(BaseModel):
    mac_address:Optional[str]=None; serial_number:Optional[str]=None; notes:Optional[str]=None
    role:Optional[str]=None; image_id:Optional[int]=None; config_id:Optional[int]=None; status:Optional[str]=None
    snmp_location:Optional[str]=None; mgmt_ip:Optional[str]=None; mgmt_prefix:Optional[int]=None; location:Optional[str]=None
class ImageCreate(BaseModel): name:str; version:str; vendor:str="Broadcom"; file_path:Optional[str]=None; active:bool=True
class ImageUpdate(BaseModel): name:Optional[str]=None; version:Optional[str]=None; vendor:Optional[str]=None; file_path:Optional[str]=None; checksum:Optional[str]=None; active:Optional[bool]=None
class ConfigCreate(BaseModel): name:str; role:str; content:Optional[str]=None; description:Optional[str]=None; active:bool=True
class ConfigUpdate(BaseModel): name:Optional[str]=None; role:Optional[str]=None; content:Optional[str]=None; description:Optional[str]=None; active:Optional[bool]=None
class RoleItem(BaseModel): name:str; description:str=""
class VendorItem(BaseModel): name:str
class DhcpReservationCreate(BaseModel): mac_address:Optional[str]=None; duid:Optional[str]=None; ip_address:str; hostname:str; ztp_url:Optional[str]=None

# ── Health + Status ──
@app.get("/api/health")
def health():
    ipv4,ipv6 = get_local_ips()
    return {"status":"ok","timestamp":now(),"ipv4":ipv4,"ipv6":ipv6,"http_active":True,"dhcp_active":check_dhcp_status(),"static_http_active":check_http_static_status()}

@app.get("/api/ztp/status")
def ztp_status():
    with get_db() as db:
        return {"active":db.execute("SELECT COUNT(*) FROM devices WHERE status='active'").fetchone()[0],
                "provisioning":db.execute("SELECT COUNT(*) FROM devices WHERE status='provisioning'").fetchone()[0],
                "error":db.execute("SELECT COUNT(*) FROM devices WHERE status='error'").fetchone()[0],
                "total":db.execute("SELECT COUNT(*) FROM devices").fetchone()[0]}

# ── DHPC / Preflight (unchanged) ──
@app.get("/api/ztp/preflight")
def preflight_check():
    checks = []
    with get_db() as db:
        cfg = {r["key"]:r["value"] for r in db.execute("SELECT key,value FROM dhcp_config").fetchall()}
        devices = db.execute("SELECT * FROM devices").fetchall()
        images = db.execute("SELECT * FROM images WHERE active=1").fetchall()
        configs = db.execute("SELECT * FROM configs WHERE active=1").fetchall()
    dhcp_ok = check_dhcp_status()
    checks.append({"item":"DHCP 服务状态","status":"pass" if dhcp_ok else "warn","detail":"isc-dhcp-server active" if dhcp_ok else "isc-dhcp-server 未运行"})
    static_ok = check_http_static_status()
    checks.append({"item":"ZTP 静态 HTTP (9777)","status":"pass" if static_ok else "warn","detail":"ztp-http.service active" if static_ok else "静态文件服务未运行"})
    checks.append({"item":"HTTP API 服务","status":"pass","detail":"API 正常响应"})
    for img in images:
        fp = img["file_path"]
        if fp and os.path.exists(fp): checks.append({"item":f"镜像: {img['name']}","status":"pass","detail":fp})
        elif fp: checks.append({"item":f"镜像: {img['name']}","status":"fail","detail":f"文件不存在: {fp}"})
        else: checks.append({"item":f"镜像: {img['name']}","status":"warn","detail":"未设置文件路径"})
    for cfg_row in configs:
        try: json.loads(cfg_row["content"] or "{}"); checks.append({"item":f"设备配置: {cfg_row['name']}","status":"pass","detail":"JSON 语法正确"})
        except Exception as e: checks.append({"item":f"设备配置: {cfg_row['name']}","status":"fail","detail":f"JSON 错误: {e}"})
    for dev in devices:
        serial = dev["serial_number"] or f"device-{dev['id']}"
        ztp_fp = ZTP_JSON_DIR / f"{serial}.json"
        cfg_fp = CONFIGS_DIR / f"{serial}_db.json"
        checks.append({"item":f"ZTP 文件: {dev['notes'] or serial}","status":"pass" if ztp_fp.exists() else "warn","detail":f"ZTP:{'✓' if ztp_fp.exists() else '✗'} Config:{'✓' if cfg_fp.exists() else '✗'}"})
    passed = sum(1 for c in checks if c["status"]=="pass")
    failed = sum(1 for c in checks if c["status"]=="fail")
    warned = sum(1 for c in checks if c["status"]=="warn")
    return {"checks":checks,"summary":{"total":len(checks),"passed":passed,"failed":failed,"warned":warned,"ready":failed==0}}

# ── DHCP Config ──
@app.get("/api/dhcp/config")
def get_dhcp_config():
    with get_db() as db: rows = db.execute("SELECT key,value FROM dhcp_config").fetchall()
    return {r["key"]:r["value"] for r in rows}

@app.put("/api/dhcp/config")
def update_dhcp_config(data:dict):
    with get_db() as db:
        for k,v in data.items(): db.execute("INSERT OR REPLACE INTO dhcp_config (key,value) VALUES (?,?)",(k,str(v)))
    return {"message":"DHCP 配置已保存"}

@app.get("/api/dhcp/reservations")
def list_reservations():
    with get_db() as db: return [rd(r) for r in db.execute("SELECT * FROM dhcp_reservations ORDER BY id").fetchall()]

@app.post("/api/dhcp/reservations")
def create_reservation(data:DhcpReservationCreate):
    with get_db() as db:
        cur = db.execute("INSERT INTO dhcp_reservations (mac_address,duid,ip_address,hostname,ztp_url) VALUES (?,?,?,?,?)",(data.mac_address,data.duid,data.ip_address,data.hostname,data.ztp_url))
        return rd(db.execute("SELECT * FROM dhcp_reservations WHERE id=?",(cur.lastrowid,)).fetchone())

@app.put("/api/dhcp/reservations/{rid}")
def update_reservation(rid:int,data:DhcpReservationCreate):
    with get_db() as db:
        if not db.execute("SELECT id FROM dhcp_reservations WHERE id=?",(rid,)).fetchone(): raise HTTPException(404)
        db.execute("UPDATE dhcp_reservations SET mac_address=?,duid=?,ip_address=?,hostname=?,ztp_url=? WHERE id=?",(data.mac_address,data.duid,data.ip_address,data.hostname,data.ztp_url,rid))
        return rd(db.execute("SELECT * FROM dhcp_reservations WHERE id=?",(rid,)).fetchone())

@app.delete("/api/dhcp/reservations/{rid}")
def delete_reservation(rid:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM dhcp_reservations WHERE id=?",(rid,)).fetchone(): raise HTTPException(404)
        db.execute("DELETE FROM dhcp_reservations WHERE id=?",(rid,))
    return {"message":"已删除"}

@app.get("/api/dhcp/generate")
def generate_dhcpd_conf():
    with get_db() as db:
        cfg = {r["key"]:r["value"] for r in db.execute("SELECT key,value FROM dhcp_config").fetchall()}
        resvs = db.execute("SELECT * FROM dhcp_reservations ORDER BY id").fetchall()
        devices = db.execute("SELECT * FROM devices").fetchall()
    router = cfg.get('router','192.168.100.1')
    next_srv = cfg.get('next_server', router)
    ztp_port = cfg.get('ztp_port','9777')
    lines = ["# dhcpd.conf — generated by ZTP Web Tool","# SONiC ZTP DHCP Server Configuration",
             "ddns-update-style none;",f"default-lease-time {cfg.get('default_lease','600')};",
             f"max-lease-time {cfg.get('max_lease','7200')};","authoritative;","",
             "# Management Network Subnet",
             f"subnet {cfg.get('subnet','192.168.100.0')} netmask {cfg.get('netmask','255.255.255.0')} {{",
             f"    range {cfg.get('range_start','192.168.100.100')} {cfg.get('range_end','192.168.100.200')};",
             f"    option routers {router};",
             f"    option broadcast-address {cfg.get('broadcast','255.255.255.255')};",
             f"    option domain-name-servers {cfg.get('dns','8.8.8.8')};"]
    if cfg.get('domain'): lines.append(f'    option domain-name "{cfg["domain"]}";')
    lines.append(f"    next-server {next_srv};")
    lines.append("    # bootfile-name is set per-device via host declarations below"); lines.append("}")
    # Reservations → host blocks
    if resvs:
        lines.append(""); lines.append("# DHCP Reservations (host blocks)"); lines.append("")
        for i, r in enumerate(resvs):
            h = r["hostname"]
            ztp_url = r["ztp_url"] if r["ztp_url"] else f"http://{next_srv}:{ztp_port}/api/ztp/default/config"
            lines.append(f"# {h}")
            if r["mac_address"]:
                lines.append(f"host {h} {{"); lines.append(f"    hardware ethernet {r['mac_address']};")
                lines.append(f"    fixed-address {r['ip_address']};"); lines.append(f'    option bootfile-name "{ztp_url}";'); lines.append("}")
            elif r["duid"]:
                lines.append(f"host {h} {{"); lines.append(f"    host-identifier option dhcp6.client-id {r['duid']};")
                lines.append(f"    fixed-address6 {r['ip_address']};"); lines.append(f'    option dhcp6.bootfile-url "{ztp_url}";'); lines.append("}")
    else:
        # Generate host blocks from devices
        devs_with_mac = [d for d in devices if d["mac_address"]]
        if devs_with_mac:
            lines.append(""); lines.append(f"# Per-Device Configuration ({len(devs_with_mac)} devices)"); lines.append("")
            for dev in devs_with_mac:
                serial = dev["serial_number"] or f"device-{dev['id']}"
                hostname = dev["notes"] or serial
                ztp_url = f"http://{next_srv}:{ztp_port}/ztp/NH-4010/{serial}.json"
                lines.append(f"# {hostname}  |  SN: {serial}  |  {dev['location'] or ''}")
                lines.append(f"host {hostname.replace(' ','-').lower()} {{")
                lines.append(f"    hardware ethernet {dev['mac_address']};")
                if dev["mgmt_ip"]: lines.append(f"    fixed-address {dev['mgmt_ip']};")
                lines.append(f'    option bootfile-name "{ztp_url}";')
                lines.append("}")
    return {"dhcpd_conf": "\n".join(lines)}

# ── Devices ──
@app.get("/api/devices")
def list_devices():
    with get_db() as db:
        rows = db.execute("SELECT d.*, i.name as image_name, c.name as config_name FROM devices d LEFT JOIN images i ON d.image_id=i.id LEFT JOIN configs c ON d.config_id=c.id ORDER BY d.id DESC").fetchall()
    return [rd(r) for r in rows]

@app.post("/api/devices")
def create_device(data:DeviceCreate):
    if not data.mac_address and not data.serial_number: raise HTTPException(400,"MAC 地址和序列号至少填一个")
    with get_db() as db:
        try:
            cur = db.execute("INSERT INTO devices (mac_address,serial_number,notes,role,image_id,config_id,snmp_location,mgmt_ip,mgmt_prefix,location) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (data.mac_address,data.serial_number,data.notes,data.role,data.image_id,data.config_id,data.snmp_location,data.mgmt_ip,data.mgmt_prefix,data.location))
            return rd(db.execute("SELECT * FROM devices WHERE id=?",(cur.lastrowid,)).fetchone())
        except sqlite3.IntegrityError as e: raise HTTPException(400,f"创建失败:{e}")

@app.put("/api/devices/{device_id}")
def update_device(device_id:int,data:DeviceUpdate):
    with get_db() as db:
        if not db.execute("SELECT id FROM devices WHERE id=?",(device_id,)).fetchone(): raise HTTPException(404)
        u={}
        for f in ["mac_address","serial_number","notes","role","image_id","config_id","status","snmp_location","mgmt_ip","mgmt_prefix","location"]:
            v=getattr(data,f,None)
            if v is not None: u[f]=v
        u["updated_at"]=now()
        if u: db.execute(f"UPDATE devices SET {','.join(k+'=?' for k in u)} WHERE id=?",(*u.values(),device_id))
        return rd(db.execute("SELECT * FROM devices WHERE id=?",(device_id,)).fetchone())

@app.delete("/api/devices/{device_id}")
def delete_device(device_id:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM devices WHERE id=?",(device_id,)).fetchone(): raise HTTPException(404)
        db.execute("DELETE FROM ztp_logs WHERE device_id=?",(device_id,))
        db.execute("DELETE FROM devices WHERE id=?",(device_id,))
    return {"message":"已删除"}

# ── Images ──
@app.get("/api/images")
def list_images():
    with get_db() as db: return [rd(r) for r in db.execute("SELECT * FROM images ORDER BY id DESC").fetchall()]

@app.post("/api/images")
def create_image(data:ImageCreate):
    with get_db() as db:
        try:
            cur=db.execute("INSERT INTO images (name,version,vendor,file_path,checksum,active) VALUES (?,?,?,?,?,?)",(data.name,data.version,data.vendor,data.file_path,"",data.active))
            return rd(db.execute("SELECT * FROM images WHERE id=?",(cur.lastrowid,)).fetchone())
        except sqlite3.IntegrityError as e: raise HTTPException(400,f"创建失败:{e}")

@app.post("/api/images/upload")
async def upload_image(name:str=Form(...),version:str=Form(...),vendor:str=Form("Broadcom"),file:UploadFile=File(None)):
    fp="";cs=""
    if file:
        fn=f"{name.replace(' ','_')}_{version}_{file.filename}"; fp=os.path.join(IMAGE_DIR,fn)
        with open(fp,"wb") as f: f.write(await file.read())
        cs=md5_file(fp)
    with get_db() as db:
        cur=db.execute("INSERT INTO images (name,version,vendor,file_path,checksum,active) VALUES (?,?,?,?,?,1)",(name,version,vendor,fp,cs))
        return rd(db.execute("SELECT * FROM images WHERE id=?",(cur.lastrowid,)).fetchone())

@app.put("/api/images/{image_id}")
def update_image(image_id:int,data:ImageUpdate):
    with get_db() as db:
        if not db.execute("SELECT id FROM images WHERE id=?",(image_id,)).fetchone(): raise HTTPException(404)
        u={}
        for f in ["name","version","vendor","file_path","checksum","active"]:
            v=getattr(data,f,None)
            if v is not None: u[f]=v
        if u: db.execute(f"UPDATE images SET {','.join(k+'=?' for k in u)} WHERE id=?",(*u.values(),image_id))
        return rd(db.execute("SELECT * FROM images WHERE id=?",(image_id,)).fetchone())

@app.delete("/api/images/{image_id}")
def delete_image(image_id:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM images WHERE id=?",(image_id,)).fetchone(): raise HTTPException(404)
        db.execute("UPDATE devices SET image_id=NULL WHERE image_id=?",(image_id,))
        db.execute("DELETE FROM images WHERE id=?",(image_id,))
    return {"message":"已删除"}

# ── Configs ──
@app.get("/api/configs")
def list_configs():
    with get_db() as db: return [rd(r) for r in db.execute("SELECT * FROM configs ORDER BY id DESC").fetchall()]
@app.post("/api/configs")
def create_config(data:ConfigCreate):
    with get_db() as db:
        try:
            cur=db.execute("INSERT INTO configs (name,role,content,description,active) VALUES (?,?,?,?,?)",(data.name,data.role,data.content,data.description,data.active))
            return rd(db.execute("SELECT * FROM configs WHERE id=?",(cur.lastrowid,)).fetchone())
        except sqlite3.IntegrityError as e: raise HTTPException(400,f"创建失败:{e}")
@app.put("/api/configs/{config_id}")
def update_config(config_id:int,data:ConfigUpdate):
    with get_db() as db:
        if not db.execute("SELECT id FROM configs WHERE id=?",(config_id,)).fetchone(): raise HTTPException(404)
        u={}
        for f in ["name","role","content","description","active"]:
            v=getattr(data,f,None)
            if v is not None: u[f]=v
        if u: db.execute(f"UPDATE configs SET {','.join(k+'=?' for k in u)} WHERE id=?",(*u.values(),config_id))
        return rd(db.execute("SELECT * FROM configs WHERE id=?",(config_id,)).fetchone())
@app.delete("/api/configs/{config_id}")
def delete_config(config_id:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM configs WHERE id=?",(config_id,)).fetchone(): raise HTTPException(404)
        db.execute("UPDATE devices SET config_id=NULL WHERE config_id=?",(config_id,))
        db.execute("DELETE FROM configs WHERE id=?",(config_id,))
    return {"message":"已删除"}
@app.get("/api/configs/template")
def get_config_template(role:str=Query("leaf")):
    return {"template":CONFIGDB_TEMPLATE,"variables":["{{HOSTNAME}}","{{MGMT_IP}}","{{MGMT_GW}}"],"description":"标准 SONiC config_db.json 模板"}

# ── Logs ──
@app.get("/api/ztp/logs")
def list_ztp_logs(device_id:Optional[int]=Query(None),limit:int=Query(50)):
    with get_db() as db:
        if device_id: rows=db.execute("SELECT l.*,d.notes as device_name FROM ztp_logs l LEFT JOIN devices d ON l.device_id=d.id WHERE l.device_id=? ORDER BY l.id DESC LIMIT ?",(device_id,limit)).fetchall()
        else: rows=db.execute("SELECT l.*,d.notes as device_name FROM ztp_logs l LEFT JOIN devices d ON l.device_id=d.id ORDER BY l.id DESC LIMIT ?",(limit,)).fetchall()
    return [rd(r) for r in rows]

# ── Deploy (simulated) ──
@app.post("/api/ztp/{device_id}/deploy")
def deploy_device(device_id:int):
    with get_db() as db:
        dev=db.execute("SELECT * FROM devices WHERE id=?",(device_id,)).fetchone()
        if not dev: raise HTTPException(404)
        n=now()
        for ev,st,dt in [("DHCP 发现","success",f"{dev['notes']} 获取到 ZTP URL"),("连通性检查","success","Ping ZTP 服务器成功"),("镜像下载","success","镜像下载完成"),("镜像安装","success","镜像已设置为默认启动项"),("配置下发","success","config_db.json 已应用"),("ZTP 完成","success",f"{dev['notes']} 部署成功")]:
            db.execute("INSERT INTO ztp_logs (device_id,event,status,details) VALUES (?,?,?,?)",(device_id,ev,st,dt))
        db.execute("UPDATE devices SET status='active',last_seen=?,updated_at=? WHERE id=?",(n,n,device_id))
    return {"message":f"设备 {dev['notes']} ZTP 部署成功","status":"active"}

# ── ZTP Config Generator ──
@app.get("/api/ztp/{device_id}/config")
def get_device_ztp_config(device_id:int):
    with get_db() as db:
        dev=db.execute("SELECT * FROM devices WHERE id=?",(device_id,)).fetchone()
        if not dev: raise HTTPException(404)
        img=db.execute("SELECT * FROM images WHERE id=?",(dev["image_id"],)).fetchone()
        cfg=db.execute("SELECT * FROM configs WHERE id=?",(dev["config_id"],)).fetchone()
        dhcp={r["key"]:r["value"] for r in db.execute("SELECT key,value FROM dhcp_config").fetchall()}
    server_ip = dhcp.get("router","192.168.100.1")
    ztp_port = dhcp.get("ztp_port","9777")
    server = f"http://{server_ip}:{ztp_port}"
    device_id_str = dev["serial_number"] or dev["mac_address"] or str(device_id)
    image_url = f"{server}/images/{os.path.basename(img['file_path'])}" if (img and img["file_path"]) else f"{server}/sonic-image.bin"
    snmp_loc = (dev.get("snmp_location") or "DataCenter-Rack01")
    vendor = img["vendor"] if img else "Broadcom"
    ztp_config = {
        "ztp": {
            "01-connectivity-check": {"description":"Verify network connectivity to ZTP server","plugin":"connectivity-check","ping-hosts":[server_ip],"ignore-result":False,"halt-on-failure":False},
            "02-image-upgrade": {"description":f"Upgrade SONiC {vendor} image using built-in firmware plugin","plugin":"firmware","install":{"url":image_url,"set-default":True,"skip-reboot":False,"version":None},"ignore-result":False,"halt-on-failure":True},
            "03-snmp-config": {"description":"Configure SNMP community strings","plugin":"snmp","community-ro":["public","monitoring"],"snmp-location":snmp_loc,"restart-agent":True,"ignore-result":False,"halt-on-failure":False},
            "04-basic-config": {"description":f"Apply specific configuration for {device_id_str}","plugin":"configdb-json","url":{"source":f"{server}/configs/{device_id_str}_db.json","destination":"/etc/sonic/config_db.json"},"clear-config":True,"save-config":True,"ignore-result":False,"halt-on-failure":True}
        }
    }
    return ztp_config

@app.get("/api/configs/{device_id}/download")
def download_device_config(device_id:int):
    with get_db() as db:
        dev=db.execute("SELECT * FROM devices WHERE id=?",(device_id,)).fetchone()
        if not dev: raise HTTPException(404)
        cfg=db.execute("SELECT * FROM configs WHERE id=?",(dev["config_id"],)).fetchone()
        if not cfg or not cfg["content"]: return {}
        dhcp={r["key"]:r["value"] for r in db.execute("SELECT key,value FROM dhcp_config").fetchall()}
        content=json.loads(cfg["content"])
    subnet = dhcp.get('subnet','192.168.100.0')
    mgmt_ip = dev.get("mgmt_ip") or f"{subnet[:-1]}{50+device_id}"
    vars_map = {"HOSTNAME":dev["notes"] or "switch","MGMT_IP":mgmt_ip,"MGMT_GW":dhcp.get("router","192.168.100.1"),"SERIAL":dev["serial_number"] or "","MAC":dev["mac_address"] or "","ROLE":dev["role"] or "leaf"}
    def replace_vars(obj):
        if isinstance(obj, str):
            for k,v in vars_map.items(): obj=obj.replace("{{"+k+"}}",str(v))
            return obj
        elif isinstance(obj, dict): return {replace_vars(k):replace_vars(v) for k,v in obj.items()}
        elif isinstance(obj, list): return [replace_vars(i) for i in obj]
        return obj
    return replace_vars(content)

# ═══════════════════════════════════════════════════════════════
#  DEPLOY-TO-DISK: Sync DB → static files for SONiC switches
# ═══════════════════════════════════════════════════════════════

@app.post("/api/ztp/deploy-to-disk")
def deploy_to_disk():
    """Generate all static files and configure services for SONiC ZTP."""
    results = []
    try:
        with get_db() as db:
            devices = [rd(r) for r in db.execute("SELECT * FROM devices").fetchall()]
            images = [rd(r) for r in db.execute("SELECT * FROM images WHERE active=1").fetchall()]
            dhcp = {r["key"]:r["value"] for r in db.execute("SELECT key,value FROM dhcp_config").fetchall()}
            all_configs = [rd(r) for r in db.execute("SELECT * FROM configs").fetchall()]

        server_ip = dhcp.get("router","192.168.100.1")
        ztp_port = dhcp.get("ztp_port","9777")
        server = f"http://{server_ip}:{ztp_port}"

        # 1. Create directories
        for d in [ZTP_JSON_DIR, CONFIGS_DIR, IMAGES_DIR]:
            d.mkdir(parents=True, exist_ok=True)
        results.append({"step":"目录创建","status":"ok","detail":f"{ZTP_JSON_DIR}, {CONFIGS_DIR}, {IMAGES_DIR}"})

        # 2. Write ZTP JSON per device
        ztp_count = 0
        for dev in devices:
            serial = dev["serial_number"] or dev["mac_address"] or f"device-{dev['id']}"
            # Build ZTP config
            img = next((i for i in images if i["id"]==dev["image_id"]), None)
            image_fn = os.path.basename(img["file_path"]) if (img and img["file_path"]) else "sonic-image.bin"
            image_url = f"{server}/images/{image_fn}"
            snmp_loc = dev.get("snmp_location") or "DataCenter"
            vendor = img["vendor"] if img else "Broadcom"
            ztp_json = {
                "ztp": {
                    "01-connectivity-check": {"description":"Verify network connectivity to ZTP server","plugin":"connectivity-check","ping-hosts":[server_ip],"ignore-result":False,"halt-on-failure":False},
                    "02-image-upgrade": {"description":f"Upgrade SONiC {vendor} image","plugin":"firmware","install":{"url":image_url,"set-default":True,"skip-reboot":False,"version":None},"ignore-result":False,"halt-on-failure":True},
                    "03-snmp-config": {"description":"Configure SNMP","plugin":"snmp","community-ro":["public","monitoring"],"snmp-location":snmp_loc,"restart-agent":True,"ignore-result":False,"halt-on-failure":False},
                    "04-basic-config": {"description":f"Apply config for {serial}","plugin":"configdb-json","url":{"source":f"{server}/configs/{serial}_db.json","destination":"/etc/sonic/config_db.json"},"clear-config":True,"save-config":True,"ignore-result":False,"halt-on-failure":True}
                }
            }
            out_path = ZTP_JSON_DIR / f"{serial}.json"
            out_path.write_text(json.dumps(ztp_json, indent=2))
            ztp_count += 1

        results.append({"step":"ZTP JSON 文件","status":"ok","detail":f"已生成 {ztp_count} 个文件 → {ZTP_JSON_DIR}"})

        # 3. Write config_db.json per device
        cfg_count = 0
        for dev in devices:
            serial = dev["serial_number"] or dev["mac_address"] or f"device-{dev['id']}"
            cfg = next((c for c in all_configs if c["id"]==dev["config_id"]), None)
            if cfg and cfg.get("content"):
                content = json.loads(cfg["content"])
                # Variable substitution
                subnet = dhcp.get('subnet','192.168.100.0')
                mgmt_ip = dev.get("mgmt_ip") or f"{subnet[:-1]}{50+dev['id']}"
                vars_map = {"HOSTNAME":dev["notes"] or "switch","MGMT_IP":mgmt_ip,"MGMT_GW":dhcp.get("router","192.168.100.1"),"SERIAL":dev["serial_number"] or "","MAC":dev["mac_address"] or "","ROLE":dev["role"] or "leaf"}
                def replace_vars_static(obj):
                    if isinstance(obj, str):
                        for k,v in vars_map.items(): obj=obj.replace("{{"+k+"}}",str(v))
                        return obj
                    elif isinstance(obj, dict): return {replace_vars_static(k):replace_vars_static(v) for k,v in obj.items()}
                    elif isinstance(obj, list): return [replace_vars_static(i) for i in obj]
                    return obj
                content = replace_vars_static(content)
                out_path = CONFIGS_DIR / f"{serial}_db.json"
                out_path.write_text(json.dumps(content, indent=4))
                cfg_count += 1

        results.append({"step":"config_db.json 文件","status":"ok","detail":f"已生成 {cfg_count} 个文件 → {CONFIGS_DIR}"})

        # 4. Copy images
        img_count = 0
        for img in images:
            if img["file_path"] and os.path.exists(img["file_path"]):
                dest = IMAGES_DIR / os.path.basename(img["file_path"])
                if not dest.exists():
                    shutil.copy2(img["file_path"], dest)
                img_count += 1
            elif img["file_path"]:
                results.append({"step":f"镜像 {img['name']}","status":"warn","detail":f"源文件不存在: {img['file_path']}"})

        results.append({"step":"镜像文件","status":"ok","detail":f"已复制 {img_count} 个镜像 → {IMAGES_DIR}"})

        # 5. Set permissions
        subprocess.run(["chmod","-R","755",str(SERVE_ROOT)], capture_output=True)
        for f in ZTP_JSON_DIR.glob("*.json"): f.chmod(0o644)
        for f in CONFIGS_DIR.glob("*_db.json"): f.chmod(0o644)
        for f in IMAGES_DIR.glob("*.bin"): f.chmod(0o644)
        results.append({"step":"文件权限","status":"ok","detail":"已设置 644/755"})

        # 6. Write dhcpd.conf
        dhcpd_content = generate_dhcpd_conf()["dhcpd_conf"]
        # Replace API URLs with static URLs
        dhcpd_content = dhcpd_content.replace(f"/api/ztp/default/config", f"/ztp/NH-4010/default.json")
        # Backup existing if any (use /tmp for non-root safety)
        if DHCP_CONF.exists():
            bak = Path(f"/tmp/dhcpd.conf.bak.{int(datetime.now().timestamp())}")
            shutil.copy2(DHCP_CONF, bak)
            results.append({"step":"dhcpd.conf 备份","status":"ok","detail":str(bak)})
        DHCP_CONF.write_text(dhcpd_content)
        # Validate syntax if dhcpd available
        try:
            r = subprocess.run(["dhcpd","-t","-cf",str(DHCP_CONF)],capture_output=True,text=True,timeout=5)
            if r.returncode == 0:
                results.append({"step":"dhcpd.conf 语法检查","status":"ok","detail":"语法正确"})
            else:
                results.append({"step":"dhcpd.conf 语法检查","status":"warn","detail":r.stderr.strip()[:200]})
        except FileNotFoundError:
            results.append({"step":"dhcpd.conf 语法检查","status":"warn","detail":"dhcpd 未安装"})
        results.append({"step":"dhcpd.conf","status":"ok","detail":f"已写入 {DHCP_CONF}"})

        # 7. Install/start static HTTP service
        _install_static_http_service()
        results.append({"step":"静态 HTTP 服务","status":"ok","detail":f"ztp-http.service started → port {STATIC_HTTP_PORT}"})

        # 8. Restart DHCP if conf changed
        if check_dhcp_status():
            subprocess.run(["systemctl","reload-or-restart","isc-dhcp-server"],capture_output=True)
            results.append({"step":"DHCP 服务重载","status":"ok","detail":"isc-dhcp-server reloaded"})

        return {"status":"success","message":"部署完成！交换机可通过 DHCP Option 67 获取 ZTP 配置","results":results,"ztp_base_url":f"http://{server_ip}:{ztp_port}","ztp_json_dir":str(ZTP_JSON_DIR)}

    except Exception as e:
        return {"status":"error","message":str(e),"results":results}

def _install_static_http_service():
    """Install/update the systemd unit for static HTTP serving."""
    unit_content = f"""[Unit]
Description=ZTP Static HTTP Server (SONiC provisioning)
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 -m http.server {STATIC_HTTP_PORT} --bind 0.0.0.0 --directory {SERVE_ROOT}
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""
    unit_path = Path("/etc/systemd/system") / HTTP_SERVICE
    unit_path.write_text(unit_content)
    subprocess.run(["systemctl","daemon-reload"],capture_output=True)
    subprocess.run(["systemctl","enable",HTTP_SERVICE],capture_output=True)
    subprocess.run(["systemctl","restart",HTTP_SERVICE],capture_output=True)

@app.get("/api/ztp/deploy-status")
def deploy_status():
    """Check the current state of all deployed static files."""
    devices_status = []
    with get_db() as db:
        devices = [rd(r) for r in db.execute("SELECT * FROM devices").fetchall()]
    for dev in devices:
        serial = dev["serial_number"] or dev["mac_address"] or f"device-{dev['id']}"
        ztp_path = ZTP_JSON_DIR / f"{serial}.json"
        cfg_path = CONFIGS_DIR / f"{serial}_db.json"
        devices_status.append({
            "id": dev["id"], "serial": serial, "notes": dev["notes"],
            "ztp_json": {"exists": ztp_path.exists(), "path": str(ztp_path), "size": ztp_path.stat().st_size if ztp_path.exists() else 0},
            "config_db": {"exists": cfg_path.exists(), "path": str(cfg_path), "size": cfg_path.stat().st_size if cfg_path.exists() else 0}
        })
    return {
        "static_http_active": check_http_static_status(),
        "dhcp_active": check_dhcp_status(),
        "serve_root": str(SERVE_ROOT),
        "dhcp_conf_exists": DHCP_CONF.exists(),
        "devices": devices_status
    }

@app.post("/api/ztp/static-http/{action}")
def manage_static_http(action: str):
    """start/stop/restart the static HTTP server."""
    if action not in ("start","stop","restart"): raise HTTPException(400,"action must be start/stop/restart")
    try:
        subprocess.run(["systemctl",action,HTTP_SERVICE],capture_output=True,check=True,timeout=10)
        return {"status":"ok","action":action,"active":check_http_static_status()}
    except subprocess.CalledProcessError as e:
        raise HTTPException(500,f"systemctl {action} failed: {e}")

# ── Roles ──
@app.get("/api/roles")
def list_roles():
    with get_db() as db: return [rd(r) for r in db.execute("SELECT * FROM roles ORDER BY id").fetchall()]
@app.post("/api/roles")
def create_role(data:RoleItem):
    with get_db() as db:
        try: cur=db.execute("INSERT INTO roles (name,description) VALUES (?,?)",(data.name,data.description)); return rd(db.execute("SELECT * FROM roles WHERE id=?",(cur.lastrowid,)).fetchone())
        except sqlite3.IntegrityError: raise HTTPException(400,"角色已存在")
@app.put("/api/roles/{rid}")
def update_role(rid:int,data:RoleItem):
    with get_db() as db:
        if not db.execute("SELECT id FROM roles WHERE id=?",(rid,)).fetchone(): raise HTTPException(404)
        db.execute("UPDATE roles SET name=?,description=? WHERE id=?",(data.name,data.description,rid))
        return rd(db.execute("SELECT * FROM roles WHERE id=?",(rid,)).fetchone())
@app.delete("/api/roles/{rid}")
def delete_role(rid:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM roles WHERE id=?",(rid,)).fetchone(): raise HTTPException(404)
        db.execute("DELETE FROM roles WHERE id=?",(rid,))
    return {"message":"已删除"}

# ── Vendors ──
@app.get("/api/vendors")
def list_vendors():
    with get_db() as db: return [rd(r) for r in db.execute("SELECT * FROM vendors ORDER BY id").fetchall()]
@app.post("/api/vendors")
def create_vendor(data:VendorItem):
    with get_db() as db:
        try: cur=db.execute("INSERT INTO vendors (name) VALUES (?)",(data.name,)); return rd(db.execute("SELECT * FROM vendors WHERE id=?",(cur.lastrowid,)).fetchone())
        except sqlite3.IntegrityError: raise HTTPException(400,"厂商已存在")
@app.put("/api/vendors/{vid}")
def update_vendor(vid:int,data:VendorItem):
    with get_db() as db:
        if not db.execute("SELECT id FROM vendors WHERE id=?",(vid,)).fetchone(): raise HTTPException(404)
        db.execute("UPDATE vendors SET name=? WHERE id=?",(data.name,vid))
        return rd(db.execute("SELECT * FROM vendors WHERE id=?",(vid,)).fetchone())
@app.delete("/api/vendors/{vid}")
def delete_vendor(vid:int):
    with get_db() as db:
        if not db.execute("SELECT id FROM vendors WHERE id=?",(vid,)).fetchone(): raise HTTPException(404)
        db.execute("DELETE FROM vendors WHERE id=?",(vid,))
    return {"message":"已删除"}

app.mount("/", StaticFiles(directory=str(BASE/"static"), html=True), name="static")

if __name__ == "__main__":
    import uvicorn; uvicorn.run(app, host="0.0.0.0", port=9000)
