#!/usr/bin/env python3
"""
MeshShare Client v2.0 – Full automatic tunnel activation via Windows service
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
import atexit
from dataclasses import dataclass, asdict
from typing import Optional, List, Dict

import requests

BACKEND_URL = "http://localhost:8080"
NODE_ID = None
WG_INTERFACE_NAME = "MeshShare"
REPORT_INTERVAL = 60
connected_peers: Dict[str, dict] = {}
active_usage_ids = []

@dataclass
class NodeInfo:
    id: str
    user_id: str
    ip: str
    wg_pub_key: str = ""
    listen_port: int = 51820
    bandwidth_mbps: int = 10
    country: str = "US"
    city: str = ""
    is_paid: bool = False
    price_per_gb: float = 0.0
    last_seen: float = 0.0
    is_online: bool = False

# ---------------------------------------------------------------------
# WIREGUARD SERVICE
# ---------------------------------------------------------------------
def find_wg_exe() -> Optional[str]:
    candidates = [
        "wg.exe",
        r"C:\Program Files\WireGuard\wg.exe",
        r"C:\Program Files (x86)\WireGuard\wg.exe",
        os.path.expandvars(r"%PROGRAMFILES%\WireGuard\wg.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\WireGuard\wg.exe"),
    ]
    for c in candidates:
        try:
            result = subprocess.run([c, "--version"], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                return c
        except:
            continue
    return None

def ensure_wireguard() -> str:
    wg = find_wg_exe()
    if wg:
        return wg
    print("⚠️ WireGuard not found. Installing...")
    if hasattr(sys, '_MEIPASS'):
        msi_path = os.path.join(sys._MEIPASS, 'wireguard-installer.exe')
        if os.path.exists(msi_path):
            subprocess.run([msi_path, '/quiet', '/norestart'], check=True, timeout=120)
            time.sleep(5)
            wg = find_wg_exe()
            if wg:
                print("✅ WireGuard installed.")
                return wg
    print("❌ Please install WireGuard manually from https://www.wireguard.com/install/")
    input("Press Enter after installation...")
    wg = find_wg_exe()
    if wg:
        return wg
    print("❌ WireGuard not found. Exiting.")
    sys.exit(1)

def run_wg(args: list) -> subprocess.CompletedProcess:
    wg = ensure_wireguard()
    cmd = [wg] + args
    return subprocess.run(cmd, capture_output=True, text=True, timeout=10)

def generate_keys() -> tuple[str, str]:
    result = run_wg(["genkey"])
    priv = result.stdout.strip()
    wg = ensure_wireguard()
    result = subprocess.run([wg, "pubkey"], input=priv, capture_output=True, text=True, timeout=5)
    pub = result.stdout.strip()
    return priv, pub

def install_wireguard_service(config_path: str, service_name: str) -> bool:
    wireguard_exe = r"C:\Program Files\WireGuard\wireguard.exe"
    if not os.path.exists(wireguard_exe):
        return False
    subprocess.run([wireguard_exe, "/uninstalltunnelservice", service_name], capture_output=True)
    cmd = [wireguard_exe, "/installtunnelservice", config_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"❌ Install failed: {result.stderr}")
        return False
    sc_cmd = ["sc", "config", f"WireGuardTunnel${service_name}", "start=", "delayed-auto"]
    subprocess.run(sc_cmd, capture_output=True, text=True)
    print(f"✅ Service installed: WireGuardTunnel${service_name}")
    return True

def start_wireguard_service(service_name: str) -> bool:
    sc_cmd = ["sc", "start", f"WireGuardTunnel${service_name}"]
    result = subprocess.run(sc_cmd, capture_output=True, text=True)
    if result.returncode == 0:
        print("✅ Service started.")
        return True
    else:
        print(f"⚠️ Could not start: {result.stderr}")
        return False

def stop_wireguard_service(service_name: str):
    sc_cmd = ["sc", "stop", f"WireGuardTunnel${service_name}"]
    subprocess.run(sc_cmd, capture_output=True, text=True)
    print(f"🛑 Service stopped: {service_name}")

# ---------------------------------------------------------------------
# NETWORK HELPERS
# ---------------------------------------------------------------------
def get_public_ip() -> str:
    try:
        r = requests.get("https://api.ipify.org", timeout=5)
        return r.text.strip()
    except:
        try:
            r = requests.get("https://ifconfig.me/ip", timeout=5)
            return r.text.strip()
        except:
            return socket.gethostbyname(socket.gethostname())

def get_local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except:
        return "127.0.0.1"
    finally:
        s.close()

# ---------------------------------------------------------------------
# TUNNEL MANAGEMENT
# ---------------------------------------------------------------------
def create_wireguard_tunnel(priv_key: str, listen_port: int, interface_name: str) -> str:
    config_dir = os.path.join(os.environ.get("USERPROFILE", "."), ".meshshare")
    os.makedirs(config_dir, exist_ok=True)
    config_path = os.path.join(config_dir, f"{interface_name}.conf")
    tun_ip_suffix = abs(hash(NODE_ID)) % 250 + 1
    tun_ip = f"10.20.30.{tun_ip_suffix}"
    config = f"""[Interface]
PrivateKey = {priv_key}
Address = {tun_ip}/24
ListenPort = {listen_port}
"""
    with open(config_path, "w") as f:
        f.write(config)
    print(f"📝 Config: {config_path}")
    print(f"🌐 Tunnel IP: {tun_ip}")

    if install_wireguard_service(config_path, interface_name):
        start_wireguard_service(interface_name)
        time.sleep(3)
        result = subprocess.run(["wg", "show", interface_name], capture_output=True, text=True)
        if result.returncode == 0:
            print("✅ Tunnel is active and ready.")
        else:
            print("⚠️ Service installed but may need a moment.")
    else:
        print("⚠️ Could not install service. Manual activation needed.")
    return tun_ip

def add_peer_to_tunnel(peer_node_id: str, peer_pub_key: str,
                       peer_endpoint: str, peer_port: int, peer_tun_ip: str,
                       interface_name: str):
    config_dir = os.path.join(os.environ.get("USERPROFILE", "."), ".meshshare")
    config_path = os.path.join(config_dir, f"{interface_name}.conf")
    if not os.path.exists(config_path):
        return
    with open(config_path) as f:
        config = f.read()
    peer_section = f"""
[Peer]
PublicKey = {peer_pub_key}
Endpoint = {peer_endpoint}:{peer_port}
AllowedIPs = {peer_tun_ip}/32, 0.0.0.0/0
PersistentKeepalive = 25
"""
    if peer_pub_key not in config:
        config += peer_section
        with open(config_path, "w") as f:
            f.write(config)
        print(f"📝 Added peer {peer_pub_key[:16]}...")
        try:
            run_wg([
                "set", interface_name,
                "peer", peer_pub_key,
                "endpoint", f"{peer_endpoint}:{peer_port}",
                "allowed-ips", "0.0.0.0/0",
                "persistent-keepalive", "25"
            ])
            print("🔗 Peer added to active tunnel")
        except Exception as e:
            print(f"⚠️ Could not update: {e}")
    else:
        print("ℹ️ Peer already in config")

def setup_tunnel_for_peers(peers: List[dict], interface_name: str):
    for peer in peers:
        if not peer.get("wg_pub_key"):
            continue
        peer_tun_suffix = abs(hash(peer["id"])) % 250 + 1
        peer_tun_ip = f"10.20.30.{peer_tun_suffix}"
        add_peer_to_tunnel(
            peer["id"],
            peer["wg_pub_key"],
            peer.get("ip", ""),
            peer.get("listen_port", 51820),
            peer_tun_ip,
            interface_name
        )

# ---------------------------------------------------------------------
# NAT & GATEWAY
# ---------------------------------------------------------------------
def enable_ip_forwarding(interface_name: str):
    try:
        subprocess.run(["netsh", "routing", "ip", "nat", "install"], capture_output=True, text=True)
        subprocess.run(["netsh", "routing", "ip", "nat", "add", "interface", interface_name], capture_output=True, text=True)
        print(f"✅ NAT enabled for {interface_name}")
        result = subprocess.run(["route", "print", "0.0.0.0"], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            if "0.0.0.0" in line and "192.168" in line:
                parts = line.split()
                if len(parts) >= 3:
                    public_if = parts[3]
                    subprocess.run(["netsh", "routing", "ip", "nat", "add", "interface", public_if, "mode", "full"], capture_output=True, text=True)
                    print(f"✅ Public interface {public_if} added.")
                    break
    except Exception as e:
        print(f"⚠️ NAT setup: {e}")

def set_default_gateway(gateway_ip: str):
    try:
        subprocess.run(["route", "delete", "0.0.0.0"], capture_output=True, text=True)
        subprocess.run(["route", "add", "0.0.0.0", "mask", "0.0.0.0", gateway_ip], capture_output=True, text=True)
        print(f"✅ Gateway set to {gateway_ip}")
    except Exception as e:
        print(f"⚠️ Could not set gateway: {e}")

# ---------------------------------------------------------------------
# USAGE REPORTING
# ---------------------------------------------------------------------
def parse_bytes(s: str) -> int:
    if not s.strip():
        return 0
    try:
        num, unit = s.split()
        num = float(num)
        unit = unit.upper()
        if unit.startswith("K"):
            return int(num * 1024)
        elif unit.startswith("M"):
            return int(num * 1024**2)
        elif unit.startswith("G"):
            return int(num * 1024**3)
        elif unit.startswith("T"):
            return int(num * 1024**4)
        return int(num)
    except:
        return 0

def get_wireguard_peer_stats(interface_name: str) -> Dict[str, dict]:
    stats = {}
    try:
        result = subprocess.run(['wg', 'show', interface_name], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return stats
        current_pub = None
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("public key:"):
                current_pub = line.split("public key:")[1].strip()
                stats[current_pub] = {'received_bytes': 0, 'sent_bytes': 0}
            elif line.startswith("transfer:") and current_pub:
                parts = line.split(",")
                for part in parts:
                    part = part.strip()
                    if "received" in part:
                        val = part.replace("received", "").strip()
                        stats[current_pub]['received_bytes'] = parse_bytes(val)
                    elif "sent" in part:
                        val = part.replace("sent", "").strip()
                        stats[current_pub]['sent_bytes'] = parse_bytes(val)
    except:
        pass
    return stats

def report_usage_loop(interface_name: str):
    global connected_peers, active_usage_ids
    while True:
        time.sleep(REPORT_INTERVAL)
        if not connected_peers:
            continue
        stats = get_wireguard_peer_stats(interface_name)
        if not stats:
            continue
        for node_id, peer_info in list(connected_peers.items()):
            pub_key = peer_info.get("pub_key")
            if not pub_key or pub_key not in stats:
                continue
            current_sent = stats[pub_key]['sent_bytes']
            current_recv = stats[pub_key]['received_bytes']
            last_sent = peer_info.get("last_sent", 0)
            last_recv = peer_info.get("last_recv", 0)
            delta_sent = max(0, current_sent - last_sent)
            delta_recv = max(0, current_recv - last_recv)
            if delta_sent > 0 or delta_recv > 0:
                try:
                    payload = {"from_node": NODE_ID, "to_node": node_id, "bytes_sent": delta_sent, "bytes_received": delta_recv}
                    r = requests.post(f"{BACKEND_URL}/api/usage/report", json=payload, timeout=5)
                    if r.status_code == 200:
                        data = r.json()
                        if data.get('usage_id'):
                            active_usage_ids.append(data['usage_id'])
                            print(f"📊 Reported {delta_sent}B sent, {delta_recv}B received")
                        connected_peers[node_id]["last_sent"] = current_sent
                        connected_peers[node_id]["last_recv"] = current_recv
                except Exception as e:
                    print(f"⚠️ Usage report error: {e}")

def complete_all_usage():
    for usage_id in active_usage_ids:
        try:
            requests.post(f"{BACKEND_URL}/api/usage/complete", json={"usage_id": usage_id}, timeout=5)
            print(f"✅ Completed usage {usage_id}")
        except:
            pass
    active_usage_ids.clear()

# ---------------------------------------------------------------------
# BACKEND API
# ---------------------------------------------------------------------
def register_node(info: NodeInfo) -> bool:
    try:
        r = requests.post(f"{BACKEND_URL}/api/nodes/register", json=asdict(info), timeout=5)
        if r.status_code == 200:
            print(f"✅ Registered: {info.id}")
            return True
        return False
    except:
        return False

def send_heartbeat():
    try:
        requests.post(f"{BACKEND_URL}/api/nodes/heartbeat", json={"node_id": NODE_ID, "latency_ms": 0}, timeout=3)
    except:
        pass

def get_nearby_nodes() -> List[dict]:
    try:
        r = requests.get(f"{BACKEND_URL}/api/nodes/nearby?node_id={NODE_ID}", timeout=5)
        if r.status_code == 200:
            return r.json()
        return []
    except:
        return []

def get_pending_connection() -> Optional[dict]:
    try:
        r = requests.get(f"{BACKEND_URL}/api/pending-connection", timeout=5)
        if r.status_code == 200:
            data = r.json()
            if data.get('status') == 'pending':
                return data
        return None
    except:
        return None

def report_connection_active(connection_id: int):
    try:
        requests.post(f"{BACKEND_URL}/api/connection-active", json={"connection_id": connection_id}, timeout=5)
    except:
        pass

# ---------------------------------------------------------------------
# BACKGROUND THREADS
# ---------------------------------------------------------------------
def heartbeat_loop():
    while True:
        time.sleep(30)
        send_heartbeat()

def discovery_and_connection_loop(args):
    connected_set = set()
    active_connection = None
    interface_name = args.interface

    while True:
        time.sleep(60)

        pending = get_pending_connection()
        if args.setup_tunnel and not active_connection and pending:
            print("\n🔗 Pending connection found!")
            provider_node = {
                "id": pending['provider_node_id'],
                "ip": pending['provider_ip'],
                "wg_pub_key": pending['provider_pub_key'],
                "listen_port": pending['provider_port']
            }
            setup_tunnel_for_peers([provider_node], interface_name)
            if args.use_gateway and args.use_gateway == provider_node['id']:
                peer_tun_suffix = abs(hash(provider_node['id'])) % 250 + 1
                peer_tun_ip = f"10.20.30.{peer_tun_suffix}"
                set_default_gateway(peer_tun_ip)
            report_connection_active(pending['connection_id'])
            active_connection = pending['connection_id']
            connected_set.add(provider_node['id'])
            continue

        peers = get_nearby_nodes()
        if peers:
            print(f"\n📡 Found {len(peers)} online peer(s)")
            for p in peers:
                price = f"${p['price_per_gb']}/GB" if p.get('is_paid') else "free"
                print(f"   {p['user_id']:15s} | {p['country']:4s} | {p['bandwidth_mbps']} Mbps | {price}")

            if args.auto_connect and args.setup_tunnel:
                for p in peers:
                    if p.get("wg_pub_key") and p["id"] not in connected_set:
                        print(f"🔗 Connecting to {p['user_id']}...")
                        setup_tunnel_for_peers([p], interface_name)
                        connected_set.add(p["id"])
                        if args.use_gateway and args.use_gateway == p["id"]:
                            peer_tun_suffix = abs(hash(p["id"])) % 250 + 1
                            peer_tun_ip = f"10.20.30.{peer_tun_suffix}"
                            set_default_gateway(peer_tun_ip)

# ---------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="MeshShare Client v2.0")
    parser.add_argument("--user", required=True, help="Web username")
    parser.add_argument("--interface", default="MeshShare", help="Unique tunnel name")
    parser.add_argument("--bandwidth", type=int, default=10, help="Mbps to share")
    parser.add_argument("--port", type=int, default=51820, help="Listen port")
    parser.add_argument("--country", default="US")
    parser.add_argument("--city", default="")
    parser.add_argument("--backend", default="http://localhost:8080")
    parser.add_argument("--paid", action="store_true")
    parser.add_argument("--price", type=float, default=0.01)
    parser.add_argument("--auto-connect", action="store_true")
    parser.add_argument("--setup-tunnel", action="store_true")
    parser.add_argument("--share", action="store_true")
    parser.add_argument("--use-gateway", type=str, default="")

    args = parser.parse_args()
    global BACKEND_URL, NODE_ID, WG_INTERFACE_NAME
    BACKEND_URL = args.backend.rstrip("/")
    WG_INTERFACE_NAME = args.interface

    print("""
╔═══════════════════════════════════════╗
║     MeshShare Client v2.0             ║
║     Fully Automatic Tunnel            ║
╚═══════════════════════════════════════╝
""")

    NODE_ID = f"{args.user}-{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    print(f"Node ID: {NODE_ID}")
    print(f"Backend: {BACKEND_URL}")
    print(f"Interface: {WG_INTERFACE_NAME}")

    ensure_wireguard()
    public_ip = get_public_ip()
    print(f"Public IP: {public_ip}")

    pub_key = ""
    if args.setup_tunnel:
        priv_key, pub_key = generate_keys()
        print(f"Public key: {pub_key[:16]}...")
        tun_ip = create_wireguard_tunnel(priv_key, args.port, WG_INTERFACE_NAME)

    if args.share:
        enable_ip_forwarding(WG_INTERFACE_NAME)

    if args.use_gateway:
        print(f"Will use gateway: {args.use_gateway}")

    node_info = NodeInfo(
        id=NODE_ID,
        user_id=args.user,
        ip=public_ip,
        wg_pub_key=pub_key,
        listen_port=args.port,
        bandwidth_mbps=args.bandwidth,
        country=args.country.upper(),
        city=args.city,
        is_paid=args.paid,
        price_per_gb=args.price,
    )
    if not register_node(node_info):
        print("❌ Registration failed. Is backend running?")
        sys.exit(1)

    threading.Thread(target=heartbeat_loop, daemon=True).start()
    threading.Thread(target=discovery_and_connection_loop, args=(args,), daemon=True).start()
    if args.setup_tunnel:
        threading.Thread(target=report_usage_loop, args=(WG_INTERFACE_NAME,), daemon=True).start()

    atexit.register(complete_all_usage)

    mode = "Provider (NAT)" if args.share else "Consumer" if args.use_gateway else "Standalone"
    print(f"""
✅ Node is live!
   • Mode: {mode}
   • Tunnel: {'Active (service)' if args.setup_tunnel else 'Not set up'}
   • Sharing: {args.bandwidth} Mbps {'(paid)' if args.paid else '(free)'}
Press Ctrl+C to stop
""")

    try:
        while True:
            time.sleep(10)
    except KeyboardInterrupt:
        print("\n👋 Shutting down...")
        if args.setup_tunnel:
            stop_wireguard_service(WG_INTERFACE_NAME)
        complete_all_usage()
        sys.exit(0)

if __name__ == "__main__":
    main()