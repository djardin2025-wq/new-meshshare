#!/usr/bin/env python3
"""
MeshShare Desktop v5.0 - Complete Application
All Features: Sharing, Consuming, Payments, Social, Admin
"""

import sys
import os
import json
import threading
import time
import subprocess
import webbrowser
import shutil
import socket
import uuid
import logging
import base64
import platform
import secrets
import re
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict, field
from typing import Optional, List, Dict, Any, Callable, Tuple
from queue import Queue, Empty
from functools import lru_cache
from tkinter import *
from tkinter import ttk, messagebox, filedialog, scrolledtext
from tkinter.font import Font

# Check dependencies
try:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
except ImportError:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "urllib3"])
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry

# ------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------
VERSION = "5.0.0"
APP_NAME = "MeshShare"
CONFIG_DIR = os.path.join(os.environ.get("USERPROFILE", "."), ".meshshare")
os.makedirs(CONFIG_DIR, exist_ok=True)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
CACHE_FILE = os.path.join(CONFIG_DIR, "cache.json")
LOG_FILE = os.path.join(CONFIG_DIR, "meshshare.log")
BACKEND_URL = os.environ.get('MESHSHARE_BACKEND', 'http://localhost:8080')

# ------------------------------------------------------------
# LOGGING
# ------------------------------------------------------------
class RotatingFileHandler(logging.Handler):
    def __init__(self, filename, max_bytes=10*1024*1024, backup_count=5):
        super().__init__()
        self.filename = filename
        self.max_bytes = max_bytes
        self.backup_count = backup_count
    
    def emit(self, record):
        try:
            if os.path.exists(self.filename) and os.path.getsize(self.filename) > self.max_bytes:
                for i in range(self.backup_count - 1, 0, -1):
                    src = f"{self.filename}.{i}"
                    dst = f"{self.filename}.{i+1}"
                    if os.path.exists(src):
                        os.rename(src, dst)
                if os.path.exists(self.filename):
                    os.rename(self.filename, f"{self.filename}.1")
            
            with open(self.filename, 'a', encoding='utf-8') as f:
                f.write(self.format(record) + '\n')
        except:
            pass

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        RotatingFileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ------------------------------------------------------------
# THEMES
# ------------------------------------------------------------
THEMES = {
    "light": {
        "bg": "#f0f2f5",
        "card": "#ffffff",
        "primary": "#1a237e",
        "secondary": "#0d47a1",
        "success": "#2e7d32",
        "danger": "#c62828",
        "warning": "#f57f17",
        "info": "#00695c",
        "text": "#1a1a2e",
        "text_light": "#546e7a",
        "shadow": "#b0bec5",
        "hover": "#e8eaf6",
        "online": "#4caf50",
        "offline": "#9e9e9e",
        "input_bg": "#ffffff",
        "input_fg": "#1a1a2e",
        "error_bg": "#ffebee",
        "error_fg": "#c62828"
    },
    "dark": {
        "bg": "#1a1a2e",
        "card": "#2d2d44",
        "primary": "#3f51b5",
        "secondary": "#2196f3",
        "success": "#4caf50",
        "danger": "#f44336",
        "warning": "#ff9800",
        "info": "#00bcd4",
        "text": "#e0e0e0",
        "text_light": "#9e9e9e",
        "shadow": "#3d3d5c",
        "hover": "#3d3d5c",
        "online": "#4caf50",
        "offline": "#616161",
        "input_bg": "#3d3d5c",
        "input_fg": "#e0e0e0",
        "error_bg": "#4a1a1a",
        "error_fg": "#ff6b6b"
    }
}

# ------------------------------------------------------------
# DATA CLASSES
# ------------------------------------------------------------
@dataclass
class UserProfile:
    id: int
    username: str
    credits: float = 0.0
    rating: float = 0.0
    total_ratings: int = 0
    location: str = ""
    phone: str = ""
    email: str = ""
    created_at: str = ""
    is_verified: bool = False
    is_admin: bool = False
    referral_code: str = ""
    referral_earnings: float = 0.0

@dataclass
class NodeInfo:
    id: str
    user_id: int
    username: str
    ip: str
    wg_pub_key: str
    listen_port: int = 51820
    bandwidth_mbps: int = 10
    country: str = "RW"
    city: str = ""
    latitude: float = 0.0
    longitude: float = 0.0
    is_paid: bool = False
    price_per_gb: float = 0.0
    rating: float = 0.0
    is_online: bool = False
    last_seen: float = 0.0

@dataclass
class PostInfo:
    id: int
    user_id: int
    username: str
    post_type: str
    price_per_gb: float
    bandwidth_mbps: int
    location: str
    description: str
    created_at: str
    status: str = "active"
    is_boosted: bool = False
    views: int = 0

@dataclass
class ConnectionInfo:
    id: int
    post_id: int
    buyer_id: int
    provider_id: int
    buyer_username: str
    provider_username: str
    status: str
    cost: float
    usage_sent: int
    usage_received: int
    started_at: str
    ended_at: str = None
    rating: int = None
    review: str = ""

@dataclass
class Notification:
    id: int
    title: str
    message: str
    type: str
    read: bool
    created_at: str
    data: dict = None

# ------------------------------------------------------------
# API CLIENT
# ------------------------------------------------------------
class MeshShareAPI:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip('/')
        self.token = None
        self.session = self._create_session()
        self.cache = {}
        self._refresh_token_thread = None
        self._stop_refresh = False
    
    def _create_session(self) -> requests.Session:
        session = requests.Session()
        retry_strategy = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "PUT", "DELETE", "OPTIONS", "TRACE", "POST"]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=20)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.timeout = (5, 30)
        return session
    
    def set_token(self, token: str):
        self.token = token
        self.session.headers.update({'Authorization': f'Bearer {token}'})
        self._start_token_refresh()
    
    def _start_token_refresh(self):
        if self._refresh_token_thread and self._refresh_token_thread.is_alive():
            return
        self._stop_refresh = False
        self._refresh_token_thread = threading.Thread(target=self._refresh_loop, daemon=True)
        self._refresh_token_thread.start()
    
    def _refresh_loop(self):
        while not self._stop_refresh:
            time.sleep(2700)  # 45 minutes
            self._refresh_token()
    
    def _refresh_token(self):
        try:
            response = self._request('POST', '/api/refresh-token', {'refresh_token': self.token})
            if response and response.get('token'):
                self.set_token(response['token'])
                logger.info("Token refreshed")
        except Exception as e:
            logger.warning(f"Token refresh failed: {e}")
    
    def _request(self, method: str, endpoint: str, data: dict = None, 
                 params: dict = None, use_cache: bool = False) -> dict:
        url = f"{self.base_url}{endpoint}"
        
        if use_cache and method == 'GET':
            cache_key = f"{method}:{endpoint}:{json.dumps(params or {})}"
            if cache_key in self.cache:
                return self.cache[cache_key]
        
        try:
            response = self.session.request(
                method=method,
                url=url,
                json=data,
                params=params,
                timeout=(5, 30)
            )
            
            if response.status_code == 401:
                self._refresh_token()
                response = self.session.request(
                    method=method,
                    url=url,
                    json=data,
                    params=params,
                    timeout=(5, 30)
                )
            
            result = response.json() if response.text else {'status': 'ok'}
            
            if use_cache and method == 'GET' and response.status_code == 200:
                self.cache[cache_key] = result
            
            return result
            
        except requests.exceptions.Timeout:
            logger.error(f"Request timeout: {endpoint}")
            return {'error': 'Request timeout', 'code': 408}
        except requests.exceptions.ConnectionError:
            logger.error(f"Connection error: {endpoint}")
            return {'error': 'Connection error - check internet', 'code': 503}
        except requests.exceptions.RequestException as e:
            logger.error(f"API Error: {e}")
            return {'error': str(e), 'code': 500}
    
    # ========== AUTH ==========
    def login(self, username: str, password: str, remember: bool = False) -> dict:
        return self._request('POST', '/api/login', {'username': username, 'password': password, 'remember': remember})
    
    def register(self, username: str, password: str, email: str, phone: str, location: str) -> dict:
        return self._request('POST', '/api/register', {
            'username': username,
            'password': password,
            'email': email,
            'phone': phone,
            'location': location
        })
    
    def logout(self) -> dict:
        return self._request('POST', '/api/logout')
    
    def reset_password(self, email: str) -> dict:
        return self._request('POST', '/api/reset-password', {'email': email})
    
    def verify_email(self, token: str) -> dict:
        return self._request('POST', '/api/verify-email', {'token': token})
    
    # ========== USER ==========
    def get_profile(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/profile', use_cache=use_cache)
    
    def update_profile(self, data: dict) -> dict:
        self.cache.clear()
        return self._request('PUT', '/api/profile', data)
    
    def change_password(self, current_password: str, new_password: str) -> dict:
        return self._request('POST', '/api/profile/change-password', {
            'current_password': current_password,
            'new_password': new_password
        })
    
    def get_credits(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/credits', use_cache=use_cache)
    
    def transfer_credits(self, username: str, amount: float) -> dict:
        return self._request('POST', '/api/credits/transfer', {'username': username, 'amount': amount})
    
    # ========== POSTS ==========
    def get_posts(self, post_type: str = None, use_cache: bool = True) -> dict:
        params = {'type': post_type} if post_type else {}
        return self._request('GET', '/api/posts', params=params, use_cache=use_cache)
    
    def get_my_posts(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/posts/my', use_cache=use_cache)
    
    def create_post(self, post_type: str, price: float, bandwidth: int, location: str, description: str) -> dict:
        self.cache.clear()
        return self._request('POST', '/api/posts', {
            'post_type': post_type,
            'price_per_gb': price,
            'bandwidth_mbps': bandwidth,
            'location': location,
            'description': description
        })
    
    def update_post(self, post_id: int, data: dict) -> dict:
        self.cache.clear()
        return self._request('PUT', f'/api/posts/{post_id}', data)
    
    def delete_post(self, post_id: int) -> dict:
        self.cache.clear()
        return self._request('DELETE', f'/api/posts/{post_id}')
    
    def boost_post(self, post_id: int) -> dict:
        self.cache.clear()
        return self._request('POST', f'/api/posts/{post_id}/boost')
    
    # ========== CONNECTIONS ==========
    def get_connections(self, status: str = None, use_cache: bool = True) -> dict:
        params = {'status': status} if status else {}
        return self._request('GET', '/api/connections', params=params, use_cache=use_cache)
    
    def request_connection(self, post_id: int, qos_level: int = 1) -> dict:
        return self._request('POST', f'/api/connections/{post_id}', {'qos_level': qos_level})
    
    def accept_connection(self, connection_id: int) -> dict:
        return self._request('POST', f'/api/connections/{connection_id}/accept')
    
    def reject_connection(self, connection_id: int) -> dict:
        return self._request('POST', f'/api/connections/{connection_id}/reject')
    
    def complete_connection(self, connection_id: int) -> dict:
        return self._request('POST', f'/api/connections/{connection_id}/complete')
    
    def rate_connection(self, connection_id: int, rating: int, review: str = '') -> dict:
        return self._request('POST', f'/api/connections/{connection_id}/rate', {
            'rating': rating,
            'review': review
        })
    
    def get_pending_connection(self) -> dict:
        return self._request('GET', '/api/pending-connection')
    
    def report_connection_active(self, connection_id: int) -> dict:
        return self._request('POST', '/api/connection-active', {'connection_id': connection_id})
    
    # ========== USAGE ==========
    def get_usage_history(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/usage/history', use_cache=use_cache)
    
    def get_usage_stats(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/usage/stats', use_cache=use_cache)
    
    # ========== PAYMENTS ==========
    def initiate_momo_payment(self, phone: str, amount: float, discount_code: str = '') -> dict:
        return self._request('POST', '/api/payments/momo/initiate', {
            'phone': phone,
            'amount': amount,
            'discount_code': discount_code
        })
    
    def get_payment_status(self, transaction_ref: str) -> dict:
        return self._request('GET', f'/api/payments/status/{transaction_ref}')
    
    def get_payment_history(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/payments/history', use_cache=use_cache)
    
    # ========== FRIENDS ==========
    def get_friends(self, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/friends', use_cache=use_cache)
    
    def get_pending_friends(self) -> dict:
        return self._request('GET', '/api/friends/pending')
    
    def add_friend(self, username: str) -> dict:
        return self._request('POST', '/api/friends/add', {'username': username})
    
    def accept_friend(self, friendship_id: int) -> dict:
        return self._request('POST', f'/api/friends/{friendship_id}/accept')
    
    def reject_friend(self, friendship_id: int) -> dict:
        return self._request('POST', f'/api/friends/{friendship_id}/reject')
    
    def remove_friend(self, friend_id: int) -> dict:
        return self._request('DELETE', f'/api/friends/{friend_id}')
    
    # ========== NOTIFICATIONS ==========
    def get_notifications(self, unread_only: bool = False, use_cache: bool = True) -> dict:
        return self._request('GET', '/api/notifications', 
                           params={'unread_only': str(unread_only).lower()},
                           use_cache=use_cache)
    
    def mark_notification_read(self, notification_id: int) -> dict:
        return self._request('POST', f'/api/notifications/{notification_id}/read')
    
    def mark_all_read(self) -> dict:
        return self._request('POST', '/api/notifications/read-all')
    
    def get_unread_count(self) -> dict:
        return self._request('GET', '/api/notifications/unread-count')
    
    # ========== NODES ==========
    def register_node(self, node_data: dict) -> dict:
        return self._request('POST', '/api/nodes/register', node_data)
    
    def heartbeat(self, node_id: str, uptime: int) -> dict:
        return self._request('POST', '/api/nodes/heartbeat', {'node_id': node_id, 'uptime': uptime})
    
    def get_nearby_nodes(self, node_id: str, lat: float = None, lon: float = None, 
                         use_cache: bool = True) -> dict:
        params = {'node_id': node_id}
        if lat and lon:
            params.update({'latitude': lat, 'longitude': lon})
        return self._request('GET', '/api/nodes/nearby', params=params, use_cache=use_cache)
    
    def get_node(self, node_id: str, use_cache: bool = True) -> dict:
        return self._request('GET', f'/api/nodes/{node_id}', use_cache=use_cache)
    
    def node_offline(self, node_id: str) -> dict:
        return self._request('POST', '/api/nodes/offline', {'node_id': node_id})
    
    # ========== GROUPS ==========
    def get_groups(self) -> dict:
        return self._request('GET', '/api/groups')
    
    def create_group(self, name: str, description: str, is_public: bool = True) -> dict:
        return self._request('POST', '/api/groups', {
            'name': name,
            'description': description,
            'is_public': is_public
        })
    
    def join_group(self, group_id: int) -> dict:
        return self._request('POST', f'/api/groups/{group_id}/join')
    
    def leave_group(self, group_id: int) -> dict:
        return self._request('POST', f'/api/groups/{group_id}/leave')
    
    # ========== MESSAGES ==========
    def get_messages(self, user_id: int) -> dict:
        return self._request('GET', '/api/messages', params={'user_id': user_id})
    
    def send_message(self, receiver_id: int, content: str) -> dict:
        return self._request('POST', '/api/messages', {
            'receiver_id': receiver_id,
            'content': content
        })
    
    def get_conversations(self) -> dict:
        return self._request('GET', '/api/messages/conversations')
    
    def get_unread_message_count(self) -> dict:
        return self._request('GET', '/api/messages/unread-count')

# ------------------------------------------------------------
# WIREGUARD MANAGER
# ------------------------------------------------------------
class WireGuardManager:
    def __init__(self):
        self.system = platform.system()
        self.wg_exe = None
        self.installed = False
        self.configs = {}
        self._find_wireguard()
    
    def _find_wireguard(self) -> bool:
        if self.system == "Windows":
            candidates = [
                "wg.exe",
                r"C:\Program Files\WireGuard\wg.exe",
                r"C:\Program Files (x86)\WireGuard\wg.exe",
                os.path.expandvars(r"%PROGRAMFILES%\WireGuard\wg.exe"),
                os.path.expandvars(r"%PROGRAMFILES(X86)%\WireGuard\wg.exe"),
            ]
        elif self.system == "Linux":
            candidates = ["wg", "/usr/bin/wg", "/usr/local/bin/wg"]
        elif self.system == "Darwin":
            candidates = ["wg", "/usr/local/bin/wg", "/opt/homebrew/bin/wg"]
        else:
            return False
        
        for c in candidates:
            try:
                result = subprocess.run([c, "--version"], capture_output=True, text=True, timeout=5)
                if result.returncode == 0:
                    self.wg_exe = c
                    self.installed = True
                    return True
            except:
                continue
        return False
    
    def install(self) -> bool:
        if self.installed:
            return True
        
        if self.system == "Windows":
            try:
                url = "https://download.wireguard.com/windows-client/wireguard-installer.exe"
                installer_path = os.path.join(CONFIG_DIR, "wireguard-installer.exe")
                response = requests.get(url, stream=True, timeout=30)
                with open(installer_path, "wb") as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                subprocess.run([installer_path, "/quiet", "/norestart"], timeout=60)
                time.sleep(5)
                return self._find_wireguard()
            except Exception as e:
                logger.error(f"WireGuard install failed: {e}")
                return False
        elif self.system == "Linux":
            try:
                subprocess.run(["sudo", "apt-get", "update"], capture_output=True, timeout=30)
                subprocess.run(["sudo", "apt-get", "install", "-y", "wireguard"], capture_output=True, timeout=60)
                return self._find_wireguard()
            except:
                return False
        elif self.system == "Darwin":
            try:
                subprocess.run(["brew", "install", "wireguard-tools"], capture_output=True, timeout=60)
                return self._find_wireguard()
            except:
                return False
        return False
    
    def generate_keys(self) -> tuple:
        if not self.installed:
            raise RuntimeError("WireGuard not installed")
        
        if self.system == "Windows":
            result = subprocess.run([self.wg_exe, "genkey"], capture_output=True, text=True, timeout=5)
            priv = result.stdout.strip()
            result = subprocess.run([self.wg_exe, "pubkey"], input=priv, capture_output=True, text=True, timeout=5)
            pub = result.stdout.strip()
        else:
            priv = subprocess.check_output(["wg", "genkey"], text=True).strip()
            pub = subprocess.check_output(["wg", "pubkey"], input=priv, text=True).strip()
        return priv, pub
    
    def create_config(self, interface_name: str, private_key: str, listen_port: int, 
                     tun_ip: str, dns: str = "1.1.1.1, 8.8.8.8") -> str:
        config_dir = os.path.join(CONFIG_DIR, "configs")
        os.makedirs(config_dir, exist_ok=True)
        config_path = os.path.join(config_dir, f"{interface_name}.conf")
        
        config = f"""[Interface]
PrivateKey = {private_key}
Address = {tun_ip}/24
ListenPort = {listen_port}
DNS = {dns}
"""
        with open(config_path, "w") as f:
            f.write(config)
        
        self.configs[interface_name] = config_path
        return config_path
    
    def install_service(self, config_path: str, service_name: str) -> bool:
        if self.system == "Windows":
            wireguard_exe = r"C:\Program Files\WireGuard\wireguard.exe"
            if not os.path.exists(wireguard_exe):
                return False
            
            subprocess.run([wireguard_exe, "/uninstalltunnelservice", service_name], capture_output=True)
            cmd = [wireguard_exe, "/installtunnelservice", config_path]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                logger.error(f"Service install failed: {result.stderr}")
                return False
            
            subprocess.run(["sc", "config", f"WireGuardTunnel${service_name}", "start=", "delayed-auto"], 
                          capture_output=True)
            return True
        
        elif self.system == "Linux":
            service_content = f"""[Unit]
Description=WireGuard Tunnel {service_name}
After=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/wg-quick up {config_path}
ExecStop=/usr/bin/wg-quick down {config_path}

[Install]
WantedBy=multi-user.target
"""
            service_path = f"/etc/systemd/system/wg-{service_name}.service"
            try:
                with open(service_path, "w") as f:
                    f.write(service_content)
                subprocess.run(["sudo", "systemctl", "daemon-reload"], capture_output=True)
                return True
            except:
                return False
        
        elif self.system == "Darwin":
            plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>wg-{service_name}</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/wg-quick</string>
        <string>up</string>
        <string>{config_path}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
</dict>
</plist>"""
            plist_path = f"/Library/LaunchDaemons/wg-{service_name}.plist"
            try:
                with open(plist_path, "w") as f:
                    f.write(plist_content)
                subprocess.run(["sudo", "launchctl", "load", plist_path], capture_output=True)
                return True
            except:
                return False
        
        return False
    
    def start_service(self, service_name: str) -> bool:
        if self.system == "Windows":
            result = subprocess.run(["sc", "start", f"WireGuardTunnel${service_name}"], capture_output=True, text=True)
            return result.returncode == 0
        elif self.system == "Linux":
            result = subprocess.run(["sudo", "systemctl", "start", f"wg-{service_name}"], capture_output=True)
            return result.returncode == 0
        elif self.system == "Darwin":
            result = subprocess.run(["sudo", "launchctl", "start", f"wg-{service_name}"], capture_output=True)
            return result.returncode == 0
        return False
    
    def stop_service(self, service_name: str) -> bool:
        if self.system == "Windows":
            result = subprocess.run(["sc", "stop", f"WireGuardTunnel${service_name}"], capture_output=True, text=True)
            return result.returncode == 0
        elif self.system == "Linux":
            result = subprocess.run(["sudo", "systemctl", "stop", f"wg-{service_name}"], capture_output=True)
            return result.returncode == 0
        elif self.system == "Darwin":
            result = subprocess.run(["sudo", "launchctl", "stop", f"wg-{service_name}"], capture_output=True)
            return result.returncode == 0
        return False
    
    def add_peer(self, interface_name: str, peer_pub_key: str, endpoint: str, 
                 port: int, allowed_ips: str = "0.0.0.0/0") -> bool:
        if not self.installed:
            return False
        
        try:
            if self.system == "Windows":
                subprocess.run([
                    self.wg_exe, "set", interface_name,
                    "peer", peer_pub_key,
                    "endpoint", f"{endpoint}:{port}",
                    "allowed-ips", allowed_ips,
                    "persistent-keepalive", "25"
                ], capture_output=True, text=True, timeout=10)
            else:
                subprocess.run([
                    "wg", "set", interface_name,
                    "peer", peer_pub_key,
                    "endpoint", f"{endpoint}:{port}",
                    "allowed-ips", allowed_ips,
                    "persistent-keepalive", "25"
                ], capture_output=True, text=True, timeout=10)
            return True
        except:
            return False
    
    def remove_peer(self, interface_name: str, peer_pub_key: str) -> bool:
        if not self.installed:
            return False
        
        try:
            if self.system == "Windows":
                subprocess.run([
                    self.wg_exe, "set", interface_name,
                    "peer", peer_pub_key,
                    "remove"
                ], capture_output=True, text=True, timeout=10)
            else:
                subprocess.run([
                    "wg", "set", interface_name,
                    "peer", peer_pub_key,
                    "remove"
                ], capture_output=True, text=True, timeout=10)
            return True
        except:
            return False
    
    def get_stats(self, interface_name: str) -> Dict[str, dict]:
        stats = {}
        if not self.installed:
            return stats
        
        try:
            if self.system == "Windows":
                result = subprocess.run([self.wg_exe, "show", interface_name], 
                                       capture_output=True, text=True, timeout=10)
            else:
                result = subprocess.run(["wg", "show", interface_name], 
                                       capture_output=True, text=True, timeout=10)
            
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
                            stats[current_pub]['received_bytes'] = self._parse_bytes(val)
                        elif "sent" in part:
                            val = part.replace("sent", "").strip()
                            stats[current_pub]['sent_bytes'] = self._parse_bytes(val)
        except:
            pass
        return stats
    
    def _parse_bytes(self, s: str) -> int:
        if not s.strip():
            return 0
        try:
            parts = s.split()
            if len(parts) >= 2:
                num = float(parts[0])
                unit = parts[1].upper()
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

# ------------------------------------------------------------
# NETWORK HELPERS
# ------------------------------------------------------------
class NetworkHelper:
    @staticmethod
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
    
    @staticmethod
    def get_location() -> tuple:
        try:
            r = requests.get("http://ip-api.com/json/", timeout=5)
            if r.status_code == 200:
                data = r.json()
                if data.get('status') == 'success':
                    return (data.get('countryCode', 'RW'), data.get('city', ''), 
                           data.get('lat', 0.0), data.get('lon', 0.0))
        except:
            pass
        return ('RW', '', 0.0, 0.0)

# ------------------------------------------------------------
# MAIN APPLICATION
# ------------------------------------------------------------
class MeshShareApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_NAME} - Internet Sharing Anywhere")
        self.root.geometry("1300x900")
        self.root.minsize(1100, 750)
        
        # Load config
        self.config = self._load_config()
        self.current_theme = self.config.get('theme', 'light')
        self.colors = THEMES[self.current_theme]
        self.root.configure(bg=self.colors["bg"])
        
        # Initialize components
        self.api = MeshShareAPI(BACKEND_URL)
        self.wg = WireGuardManager()
        self.toast = None
        
        # Application state
        self.user: Optional[UserProfile] = None
        self.node_id: Optional[str] = None
        self.node_config: dict = {}
        self.is_sharing = False
        self.is_connected = False
        self.client_process = None
        self.connected_peers = set()
        self.start_time = time.time()
        self.update_running = False
        self.selected_peer = None
        
        # UI variables
        self.status_var = StringVar(value="Ready")
        self.balance_var = StringVar(value="0.00 GB")
        self.sharing_status_var = StringVar(value="● Offline")
        self.connection_status_var = StringVar(value="Not connected")
        self.notification_count_var = StringVar(value="0")
        
        # Load saved session
        token = self.config.get('token')
        if token:
            self.api.set_token(token)
        
        # Create UI
        self._create_menu()
        self._create_top_bar()
        self._create_main_panel()
        self._create_bottom_bar()
        
        # Check WireGuard
        self._check_wireguard()
        
        # Start background updates
        self._start_updater()
        
        # Auto-login
        if self.api.token:
            self.root.after(1000, self._auto_login)
        
        # Window close handler
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        
        # Keyboard shortcuts
        self._setup_shortcuts()
        
        # Load initial data
        self._refresh_all()
    
    # ============================================================
    # CONFIGURATION
    # ============================================================
    def _load_config(self) -> dict:
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r') as f:
                    return json.load(f)
            except:
                return {}
        return {}
    
    def _save_config(self):
        try:
            with open(CONFIG_FILE, 'w') as f:
                json.dump(self.config, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save config: {e}")
    
    # ============================================================
    # UI CREATION
    # ============================================================
    def _create_menu(self):
        menubar = Menu(self.root)
        self.root.config(menu=menubar)
        
        # File menu
        file_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Login (Ctrl+L)", command=self._show_login)
        file_menu.add_command(label="Register", command=self._show_register)
        file_menu.add_separator()
        file_menu.add_command(label="Exit (Ctrl+Q)", command=self._on_closing)
        
        # View menu
        view_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="View", menu=view_menu)
        view_menu.add_command(label="Dashboard", command=lambda: self.notebook.select(0))
        view_menu.add_command(label="Marketplace", command=lambda: self.notebook.select(1))
        view_menu.add_command(label="Peers", command=lambda: self.notebook.select(2))
        view_menu.add_command(label="Usage", command=lambda: self.notebook.select(3))
        view_menu.add_command(label="Settings", command=lambda: self.notebook.select(4))
        view_menu.add_separator()
        view_menu.add_command(label="Toggle Theme", command=self._toggle_theme)
        
        # Actions menu
        actions_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Actions", menu=actions_menu)
        actions_menu.add_command(label="New Post (Ctrl+N)", command=self._show_create_post)
        actions_menu.add_command(label="Buy Credits", command=self._show_buy_credits)
        actions_menu.add_command(label="Refresh (F5)", command=self._refresh_all)
        actions_menu.add_command(label="Start Sharing", command=self._toggle_sharing)
        
        # Help menu
        help_menu = Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Help", menu=help_menu)
        help_menu.add_command(label="Keyboard Shortcuts", command=self._show_shortcuts)
        help_menu.add_command(label="Documentation", command=self._open_docs)
        help_menu.add_command(label="About", command=self._show_about)
    
    def _create_top_bar(self):
        top = Frame(self.root, bg=self.colors["primary"], height=65)
        top.pack(fill=X, side=TOP)
        top.pack_propagate(False)
        
        # Logo
        logo = Label(top, text="🌐 MeshShare", font=("Segoe UI", 20, "bold"),
                     bg=self.colors["primary"], fg="white")
        logo.pack(side=LEFT, padx=20)
        
        # Status indicator
        status_frame = Frame(top, bg=self.colors["primary"])
        status_frame.pack(side=RIGHT, padx=20)
        
        self.status_indicator = Label(status_frame, textvariable=self.sharing_status_var,
                                      font=("Segoe UI", 11), bg=self.colors["primary"],
                                      fg=self.colors["offline"])
        self.status_indicator.pack(side=RIGHT, padx=5)
        
        # Balance
        balance_label = Label(status_frame, textvariable=self.balance_var,
                              font=("Segoe UI", 14, "bold"),
                              bg=self.colors["primary"], fg="#ffd54f")
        balance_label.pack(side=RIGHT, padx=15)
        
        # User
        self.user_label = Label(status_frame, text="Not logged in",
                                font=("Segoe UI", 11), bg=self.colors["primary"],
                                fg="white")
        self.user_label.pack(side=RIGHT, padx=10)
        
        # Auth button
        self.auth_btn = Button(top, text="Login", font=("Segoe UI", 10),
                               bg=self.colors["secondary"], fg="white",
                               relief=FLAT, padx=20, pady=5,
                               command=self._show_login)
        self.auth_btn.pack(side=RIGHT, padx=5)
    
    def _create_bottom_bar(self):
        bottom = Frame(self.root, bg=self.colors["primary"], height=30)
        bottom.pack(fill=X, side=BOTTOM)
        bottom.pack_propagate(False)
        
        # Status
        status_label = Label(bottom, textvariable=self.status_var,
                             font=("Segoe UI", 9), bg=self.colors["primary"],
                             fg="white")
        status_label.pack(side=LEFT, padx=15)
        
        # Version
        version_label = Label(bottom, text=f"v{VERSION}",
                              font=("Segoe UI", 9), bg=self.colors["primary"],
                              fg="#90caf9")
        version_label.pack(side=RIGHT, padx=15)
    
    def _create_main_panel(self):
        main = Frame(self.root, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=15, pady=10)
        
        self.notebook = ttk.Notebook(main)
        self.notebook.pack(fill=BOTH, expand=True)
        
        # Create tabs
        self._create_dashboard_tab()
        self._create_marketplace_tab()
        self._create_peers_tab()
        self._create_usage_tab()
        self._create_settings_tab()
    
    def _create_dashboard_tab(self):
        tab = Frame(self.notebook, bg=self.colors["bg"])
        self.notebook.add(tab, text="📊 Dashboard")
        
        # Left column
        left = Frame(tab, bg=self.colors["bg"], width=380)
        left.pack(side=LEFT, fill=Y, padx=(0, 10))
        left.pack_propagate(False)
        
        # User card
        user_card = self._create_card(left)
        Label(user_card, text="👤 User Profile", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 5))
        
        self.profile_name = Label(user_card, text="Not logged in",
                                  font=("Segoe UI", 12, "bold"),
                                  bg=self.colors["card"])
        self.profile_name.pack(anchor=W, padx=15)
        
        self.profile_location = Label(user_card, text="",
                                      font=("Segoe UI", 10),
                                      bg=self.colors["card"],
                                      fg=self.colors["text_light"])
        self.profile_location.pack(anchor=W, padx=15)
        
        self.profile_rating = Label(user_card, text="⭐ 0.0 (0 reviews)",
                                    font=("Segoe UI", 10),
                                    bg=self.colors["card"])
        self.profile_rating.pack(anchor=W, padx=15, pady=(5, 10))
        
        # Balance card
        balance_card = self._create_card(left)
        Label(balance_card, text="💰 Balance", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        self.balance_display = Label(balance_card, textvariable=self.balance_var,
                                     font=("Segoe UI", 28, "bold"),
                                     bg=self.colors["card"],
                                     fg=self.colors["primary"])
        self.balance_display.pack(anchor=W, padx=15, pady=5)
        
        btn_frame = Frame(balance_card, bg=self.colors["card"])
        btn_frame.pack(fill=X, padx=15, pady=(0, 10))
        
        Button(btn_frame, text="Buy Credits", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=15, pady=5, command=self._show_buy_credits).pack(side=LEFT, padx=(0, 5))
        
        self.share_btn = Button(btn_frame, text="Start Sharing", font=("Segoe UI", 10),
                                bg=self.colors["secondary"], fg="white", relief=FLAT,
                                padx=15, pady=5, command=self._toggle_sharing)
        self.share_btn.pack(side=LEFT)
        
        # Right column - Feed
        right = Frame(tab, bg=self.colors["bg"])
        right.pack(side=RIGHT, fill=BOTH, expand=True)
        
        feed_card = self._create_card(right)
        Label(feed_card, text="📡 Activity Feed", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        self.feed_list = Listbox(feed_card, font=("Segoe UI", 10),
                                 bg=self.colors["bg"], relief=FLAT, bd=0,
                                 selectbackground=self.colors["secondary"],
                                 selectforeground="white", height=10)
        self.feed_list.pack(fill=BOTH, expand=True, padx=15, pady=(5, 10))
    
    def _create_marketplace_tab(self):
        tab = Frame(self.notebook, bg=self.colors["bg"])
        self.notebook.add(tab, text="🛒 Marketplace")
        
        # Controls
        controls = Frame(tab, bg=self.colors["bg"])
        controls.pack(fill=X, padx=10, pady=5)
        
        Label(controls, text="Filter:", font=("Segoe UI", 10),
              bg=self.colors["bg"]).pack(side=LEFT, padx=5)
        
        self.filter_var = StringVar(value="all")
        filter_combo = ttk.Combobox(controls, textvariable=self.filter_var,
                                   values=["all", "free", "sell", "buy"],
                                   state="readonly", width=10)
        filter_combo.pack(side=LEFT, padx=5)
        filter_combo.bind("<<ComboboxSelected>>", lambda e: self._load_marketplace())
        
        Button(controls, text="🔄 Refresh", font=("Segoe UI", 10),
               bg=self.colors["info"], fg="white", relief=FLAT,
               padx=15, pady=3, command=self._load_marketplace).pack(side=RIGHT, padx=5)
        
        Button(controls, text="+ New Post", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=15, pady=3, command=self._show_create_post).pack(side=RIGHT, padx=5)
        
        # Posts container
        self.posts_container = Frame(tab, bg=self.colors["bg"])
        self.posts_container.pack(fill=BOTH, expand=True, padx=10, pady=5)
        
        self.post_widgets = []
    
    def _create_peers_tab(self):
        tab = Frame(self.notebook, bg=self.colors["bg"])
        self.notebook.add(tab, text="🔄 Peers")
        
        # Split view
        left = Frame(tab, bg=self.colors["bg"], width=400)
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 5))
        
        right = Frame(tab, bg=self.colors["bg"], width=400)
        right.pack(side=RIGHT, fill=BOTH, expand=True, padx=(5, 0))
        
        # Online peers
        peers_card = self._create_card(left)
        Label(peers_card, text="🟢 Online Peers", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        self.peers_list = Listbox(peers_card, font=("Segoe UI", 10),
                                  bg=self.colors["bg"], relief=FLAT, bd=0,
                                  selectbackground=self.colors["secondary"],
                                  selectforeground="white", height=12)
        self.peers_list.pack(fill=BOTH, expand=True, padx=15, pady=5)
        self.peers_list.bind("<Double-Button-1>", self._on_peer_select)
        
        # Connect buttons
        btn_frame = Frame(peers_card, bg=self.colors["card"])
        btn_frame.pack(fill=X, padx=15, pady=(0, 10))
        
        self.connect_btn = Button(btn_frame, text="🔗 Connect", font=("Segoe UI", 10),
                                  bg=self.colors["secondary"], fg="white", relief=FLAT,
                                  padx=15, pady=5, command=self._connect_to_selected_peer)
        self.connect_btn.pack(side=LEFT, padx=(0, 5))
        
        self.disconnect_btn = Button(btn_frame, text="⛔ Disconnect", font=("Segoe UI", 10),
                                     bg=self.colors["danger"], fg="white", relief=FLAT,
                                     padx=15, pady=5, command=self._disconnect_peer)
        self.disconnect_btn.pack(side=LEFT)
        
        Button(btn_frame, text="🔄 Refresh", font=("Segoe UI", 10),
               bg=self.colors["info"], fg="white", relief=FLAT,
               padx=15, pady=5, command=self._load_peers).pack(side=RIGHT)
    
    def _create_usage_tab(self):
        tab = Frame(self.notebook, bg=self.colors["bg"])
        self.notebook.add(tab, text="📊 Usage")
        
        # Stats cards
        stats_frame = Frame(tab, bg=self.colors["bg"])
        stats_frame.pack(fill=X, padx=10, pady=5)
        
        for label, var in [
            ("Today", "today_usage"),
            ("This Week", "week_usage"),
            ("Total Shared", "total_usage"),
            ("Earnings", "earnings")
        ]:
            card = self._create_card(stats_frame, width=200)
            card.pack(side=LEFT, padx=5, fill=X, expand=True)
            Label(card, text=label, font=("Segoe UI", 9),
                  bg=self.colors["card"], fg=self.colors["text_light"]).pack(anchor=W, padx=10, pady=(5, 0))
            setattr(self, f"{var}_label", Label(card, text="0.00 GB", 
                                                font=("Segoe UI", 16, "bold"),
                                                bg=self.colors["card"], fg=self.colors["primary"]))
            getattr(self, f"{var}_label").pack(anchor=W, padx=10, pady=(0, 5))
        
        # Usage table
        table_card = self._create_card(tab)
        table_card.pack(fill=BOTH, expand=True, padx=10, pady=5)
        
        Label(table_card, text="📋 Usage History", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        columns = ("Peer", "Direction", "Sent", "Received", "Cost", "Status", "Duration")
        self.usage_tree = ttk.Treeview(table_card, columns=columns, show="headings", height=12)
        for col in columns:
            self.usage_tree.heading(col, text=col)
            self.usage_tree.column(col, width=100)
        self.usage_tree.pack(fill=BOTH, expand=True, padx=15, pady=(5, 10))
    
    def _create_settings_tab(self):
        tab = Frame(self.notebook, bg=self.colors["bg"])
        self.notebook.add(tab, text="⚙️ Settings")
        
        # General
        general_card = self._create_card(tab)
        general_card.pack(fill=X, padx=10, pady=5)
        
        Label(general_card, text="⚙️ General Settings", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        settings_frame = Frame(general_card, bg=self.colors["card"])
        settings_frame.pack(fill=X, padx=15, pady=10)
        
        self.auto_start_var = BooleanVar(value=self.config.get('auto_start', False))
        Checkbutton(settings_frame, text="Start with system", variable=self.auto_start_var,
                   bg=self.colors["card"], fg=self.colors["text"],
                   font=("Segoe UI", 10)).pack(anchor=W, pady=2)
        
        self.auto_connect_var = BooleanVar(value=self.config.get('auto_connect', False))
        Checkbutton(settings_frame, text="Auto-connect on startup", variable=self.auto_connect_var,
                   bg=self.colors["card"], fg=self.colors["text"],
                   font=("Segoe UI", 10)).pack(anchor=W, pady=2)
        
        self.notifications_var = BooleanVar(value=self.config.get('notifications', True))
        Checkbutton(settings_frame, text="Show notifications", variable=self.notifications_var,
                   bg=self.colors["card"], fg=self.colors["text"],
                   font=("Segoe UI", 10)).pack(anchor=W, pady=2)
        
        # Network
        network_card = self._create_card(tab)
        network_card.pack(fill=X, padx=10, pady=5)
        
        Label(network_card, text="🌐 Network Settings", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        net_frame = Frame(network_card, bg=self.colors["card"])
        net_frame.pack(fill=X, padx=15, pady=10)
        
        Label(net_frame, text="Listen Port:", font=("Segoe UI", 10),
              bg=self.colors["card"]).grid(row=0, column=0, sticky=W, pady=2)
        self.port_var = StringVar(value=self.config.get('listen_port', '51820'))
        Entry(net_frame, textvariable=self.port_var, width=10,
              font=("Segoe UI", 10), bg=self.colors["input_bg"],
              fg=self.colors["input_fg"]).grid(row=0, column=1, sticky=W, padx=10, pady=2)
        
        Label(net_frame, text="Bandwidth (Mbps):", font=("Segoe UI", 10),
              bg=self.colors["card"]).grid(row=1, column=0, sticky=W, pady=2)
        self.bandwidth_var = StringVar(value=self.config.get('bandwidth', '10'))
        Entry(net_frame, textvariable=self.bandwidth_var, width=10,
              font=("Segoe UI", 10), bg=self.colors["input_bg"],
              fg=self.colors["input_fg"]).grid(row=1, column=1, sticky=W, padx=10, pady=2)
        
        # Save button
        Button(tab, text="💾 Save Settings", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=20, pady=10, command=self._save_settings).pack(pady=20)
        
        # Logs
        logs_card = self._create_card(tab)
        logs_card.pack(fill=BOTH, expand=True, padx=10, pady=5)
        
        Label(logs_card, text="📋 Logs", font=("Segoe UI", 14, "bold"),
              bg=self.colors["card"]).pack(anchor=W, padx=15, pady=(10, 0))
        
        self.log_text = scrolledtext.ScrolledText(logs_card, font=("Consolas", 9),
                                                  bg=self.colors["input_bg"],
                                                  fg=self.colors["input_fg"],
                                                  relief=FLAT, height=8)
        self.log_text.pack(fill=BOTH, expand=True, padx=15, pady=(5, 10))
        
        Button(logs_card, text="Clear Logs", font=("Segoe UI", 10),
               bg=self.colors["danger"], fg="white", relief=FLAT,
               padx=15, pady=5, command=lambda: self.log_text.delete(1.0, END)).pack(pady=(0, 10))
    
    def _create_card(self, parent, **kwargs):
        card = Frame(parent, bg=self.colors["card"], **kwargs)
        card.config(highlightbackground=self.colors["shadow"], highlightthickness=1)
        return card
    
    # ============================================================
    # KEYBOARD SHORTCUTS
    # ============================================================
    def _setup_shortcuts(self):
        self.root.bind("<Control-n>", lambda e: self._show_create_post())
        self.root.bind("<Control-r>", lambda e: self._refresh_all())
        self.root.bind("<Control-q>", lambda e: self._on_closing())
        self.root.bind("<Control-l>", lambda e: self._show_login())
        self.root.bind("<F5>", lambda e: self._refresh_all())
        self.root.bind("<Escape>", lambda e: self.root.focus())
    
    def _show_shortcuts(self):
        shortcuts = """
        Keyboard Shortcuts:
        Ctrl+N  - New Post
        Ctrl+R  - Refresh
        Ctrl+L  - Login
        Ctrl+Q  - Quit
        F5      - Refresh
        Escape  - Focus main window
        """
        messagebox.showinfo("Keyboard Shortcuts", shortcuts)
    
    # ============================================================
    # THEME
    # ============================================================
    def _toggle_theme(self):
        self.current_theme = "dark" if self.current_theme == "light" else "light"
        self.colors = THEMES[self.current_theme]
        self.config['theme'] = self.current_theme
        self._save_config()
        self._apply_theme()
    
    def _apply_theme(self):
        self.root.configure(bg=self.colors["bg"])
        self._update_widgets(self.root)
    
    def _update_widgets(self, widget):
        if isinstance(widget, (Frame, LabelFrame)):
            widget.configure(bg=self.colors["bg"])
        elif isinstance(widget, Label):
            widget.configure(bg=self.colors["bg"], fg=self.colors["text"])
        elif isinstance(widget, Entry):
            widget.configure(bg=self.colors["input_bg"], fg=self.colors["input_fg"])
        elif isinstance(widget, Text):
            widget.configure(bg=self.colors["input_bg"], fg=self.colors["input_fg"])
        
        for child in widget.winfo_children():
            self._update_widgets(child)
    
    # ============================================================
    # AUTHENTICATION
    # ============================================================
    def _show_login(self):
        dialog = Toplevel(self.root)
        dialog.title("Login")
        dialog.geometry("450x420")
        dialog.resizable(False, False)
        dialog.configure(bg=self.colors["bg"])
        dialog.transient(self.root)
        dialog.grab_set()
        
        main = Frame(dialog, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=30, pady=25)
        
        Label(main, text="🔐 Login", font=("Segoe UI", 18, "bold"),
              bg=self.colors["bg"], fg=self.colors["primary"]).pack(pady=(0, 20))
        
        Label(main, text="Username", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        username_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                             bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                             highlightthickness=1)
        username_entry.pack(fill=X, pady=(0, 10))
        username_entry.focus()
        
        Label(main, text="Password", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        password_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                             bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                             highlightthickness=1, show="*")
        password_entry.pack(fill=X, pady=(0, 10))
        
        remember_var = BooleanVar(value=self.config.get('remember_me', False))
        Checkbutton(main, text="Remember me", variable=remember_var,
                   bg=self.colors["bg"], fg=self.colors["text"],
                   font=("Segoe UI", 10)).pack(anchor=W, pady=(0, 10))
        
        def do_login():
            username = username_entry.get().strip()
            password = password_entry.get()
            
            if not username or not password:
                messagebox.showerror("Error", "Please enter username and password")
                return
            
            self.status_var.set("Logging in...")
            result = self.api.login(username, password, remember_var.get())
            
            if result.get('error'):
                messagebox.showerror("Login Failed", result.get('error'))
                self.status_var.set("Login failed")
                return
            
            if result.get('token'):
                self.api.set_token(result['token'])
                self.config['token'] = result['token']
                self.config['remember_me'] = remember_var.get()
                self._save_config()
                self._load_user_profile()
                dialog.destroy()
                self.status_var.set(f"Logged in as {username}")
                self._show_toast("Welcome", f"Hello {username}!", "success")
            else:
                messagebox.showerror("Login Failed", "Invalid response from server")
        
        username_entry.bind("<Return>", lambda e: password_entry.focus())
        password_entry.bind("<Return>", lambda e: do_login())
        
        Button(main, text="Login", font=("Segoe UI", 10),
               bg=self.colors["secondary"], fg="white", relief=FLAT,
               padx=20, pady=8, command=do_login).pack(pady=10)
        
        Button(main, text="Forgot Password?", font=("Segoe UI", 9),
               bg=self.colors["bg"], fg=self.colors["secondary"], relief=FLAT,
               command=lambda: [dialog.destroy(), self._show_reset_password()]).pack()
        
        Label(main, text="Don't have an account?", font=("Segoe UI", 9),
              bg=self.colors["bg"], fg=self.colors["text_light"]).pack(pady=(10, 0))
        
        Button(main, text="Register", font=("Segoe UI", 9),
               bg=self.colors["bg"], fg=self.colors["secondary"], relief=FLAT,
               command=lambda: [dialog.destroy(), self._show_register()]).pack()
    
    def _show_register(self):
        dialog = Toplevel(self.root)
        dialog.title("Register")
        dialog.geometry("500x600")
        dialog.resizable(False, False)
        dialog.configure(bg=self.colors["bg"])
        dialog.transient(self.root)
        dialog.grab_set()
        
        main = Frame(dialog, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=30, pady=20)
        
        Label(main, text="📝 Create Account", font=("Segoe UI", 18, "bold"),
              bg=self.colors["bg"], fg=self.colors["primary"]).pack(pady=(0, 15))
        
        fields = [
            ("Username", "username_entry", True),
            ("Email", "email_entry", False),
            ("Phone", "phone_entry", True),
            ("Location", "location_entry", True),
            ("Password", "password_entry", True),
            ("Confirm Password", "confirm_entry", True),
            ("Referral Code", "referral_entry", False)
        ]
        
        entries = {}
        for label, key, required in fields:
            Label(main, text=label + (" *" if required else ""), font=("Segoe UI", 10),
                  bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
            is_password = "password" in label.lower()
            entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                         bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                         highlightthickness=1, show="*" if is_password else "")
            entry.pack(fill=X, pady=(0, 8))
            entries[key] = entry
        
        def do_register():
            username = entries["username_entry"].get().strip()
            email = entries["email_entry"].get().strip()
            phone = entries["phone_entry"].get().strip()
            location = entries["location_entry"].get().strip()
            password = entries["password_entry"].get()
            confirm = entries["confirm_entry"].get()
            referral = entries["referral_entry"].get().strip()
            
            if not all([username, phone, location, password]):
                messagebox.showerror("Error", "Please fill in all required fields")
                return
            
            if password != confirm:
                messagebox.showerror("Error", "Passwords do not match")
                return
            
            if len(password) < 6:
                messagebox.showerror("Error", "Password must be at least 6 characters")
                return
            
            self.status_var.set("Registering...")
            result = self.api.register(username, password, email, phone, location)
            
            if result.get('error'):
                messagebox.showerror("Registration Failed", result.get('error'))
                self.status_var.set("Registration failed")
                return
            
            messagebox.showinfo("Success", 
                "Account created! Please check your email for verification.")
            dialog.destroy()
            self._show_login()
        
        Button(main, text="Register", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=20, pady=8, command=do_register).pack(pady=10)
    
    def _show_reset_password(self):
        dialog = Toplevel(self.root)
        dialog.title("Reset Password")
        dialog.geometry("400x250")
        dialog.resizable(False, False)
        dialog.configure(bg=self.colors["bg"])
        dialog.transient(self.root)
        dialog.grab_set()
        
        main = Frame(dialog, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=30, pady=30)
        
        Label(main, text="🔑 Reset Password", font=("Segoe UI", 16, "bold"),
              bg=self.colors["bg"], fg=self.colors["primary"]).pack(pady=(0, 20))
        
        Label(main, text="Enter your email address", font=("Segoe UI", 10),
              bg=self.colors["bg"], fg=self.colors["text_light"]).pack()
        
        email_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                           bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                           highlightthickness=1)
        email_entry.pack(fill=X, pady=(10, 20))
        email_entry.focus()
        
        def do_reset():
            email = email_entry.get().strip()
            if not email:
                messagebox.showerror("Error", "Please enter your email")
                return
            
            self.status_var.set("Sending reset link...")
            result = self.api.reset_password(email)
            
            if result.get('error'):
                messagebox.showerror("Error", result.get('error'))
                self.status_var.set("Reset failed")
            else:
                messagebox.showinfo("Success", 
                    "Password reset link sent to your email.\nPlease check your inbox.")
                self.status_var.set("Reset link sent")
                dialog.destroy()
        
        Button(main, text="Send Reset Link", font=("Segoe UI", 10),
               bg=self.colors["primary"], fg="white", relief=FLAT,
               padx=20, pady=8, command=do_reset).pack()
    
    def _auto_login(self):
        if self.api.token:
            result = self.api.get_profile(use_cache=False)
            if not result.get('error'):
                self._load_user_profile_data(result)
    
    def _load_user_profile(self):
        result = self.api.get_profile(use_cache=False)
        if result and not result.get('error'):
            self._load_user_profile_data(result)
    
    def _load_user_profile_data(self, data):
        self.user = UserProfile(
            id=data.get('id', 0),
            username=data.get('username', ''),
            credits=data.get('credits', 0),
            rating=data.get('rating', 0),
            total_ratings=data.get('total_ratings', 0),
            location=data.get('location', ''),
            phone=data.get('phone', ''),
            email=data.get('email', ''),
            is_verified=data.get('is_verified', False),
            is_admin=data.get('is_admin', False),
            referral_code=data.get('referral_code', ''),
            referral_earnings=data.get('referral_earnings', 0)
        )
        self._update_ui()
        self._register_node()
        self.auth_btn.config(text="Logout", command=self._logout)
        self.user_label.config(text=self.user.username)
        self.balance_var.set(f"{self.user.credits:.2f} GB")
        self.profile_name.config(text=self.user.username)
        self.profile_location.config(text=self.user.location or "Location not set")
        self.profile_rating.config(text=f"⭐ {self.user.rating:.1f} ({self.user.total_ratings} reviews)")
        self.status_var.set(f"Welcome, {self.user.username}!")
        self._refresh_all()
    
    def _logout(self):
        if self.is_sharing:
            self._stop_sharing()
        if self.is_connected:
            self._disconnect_peer()
        
        self.api.logout()
        self.api.token = None
        self.user = None
        self.config.pop('token', None)
        self._save_config()
        
        self.auth_btn.config(text="Login", command=self._show_login)
        self.user_label.config(text="Not logged in")
        self.balance_var.set("0.00 GB")
        self.profile_name.config(text="Not logged in")
        self.profile_location.config(text="")
        self.profile_rating.config(text="")
        self.status_var.set("Logged out")
        self._show_toast("Logged Out", "You have been logged out", "info")
    
    def _update_ui(self):
        if self.user:
            self.profile_name.config(text=self.user.username)
            self.profile_location.config(text=self.user.location or "Location not set")
            self.profile_rating.config(text=f"⭐ {self.user.rating:.1f} ({self.user.total_ratings} reviews)")
            self.balance_var.set(f"{self.user.credits:.2f} GB")
    
    # ============================================================
    # NODE MANAGEMENT
    # ============================================================
    def _register_node(self):
        if not self.user:
            return
        
        public_ip = NetworkHelper.get_public_ip()
        country, city, lat, lon = NetworkHelper.get_location()
        
        self.node_id = f"{self.user.username}-{socket.gethostname()}-{secrets.token_hex(4)}"
        private_key, public_key = self.wg.generate_keys()
        
        node_data = {
            'id': self.node_id,
            'user_id': self.user.id,
            'username': self.user.username,
            'ip': public_ip,
            'wg_pub_key': public_key,
            'listen_port': int(self.port_var.get() or 51820),
            'bandwidth_mbps': int(self.bandwidth_var.get() or 10),
            'country': country,
            'city': city,
            'latitude': lat,
            'longitude': lon,
            'is_paid': False,
            'price_per_gb': 0
        }
        
        result = self.api.register_node(node_data)
        if not result.get('error'):
            self.node_config = node_data
            self.config['node_id'] = self.node_id
            self._save_config()
            self._start_heartbeat()
            self.log(f"✅ Node registered: {self.node_id[:16]}...")
    
    def _start_heartbeat(self):
        def heartbeat_loop():
            while True:
                time.sleep(30)
                if self.node_id and self.api.token:
                    uptime = int(time.time() - self.start_time)
                    self.api.heartbeat(self.node_id, uptime)
        
        threading.Thread(target=heartbeat_loop, daemon=True).start()
    
    # ============================================================
    # SHARING
    # ============================================================
    def _toggle_sharing(self):
        if not self.user:
            messagebox.showerror("Error", "Please login first")
            return
        
        if not self.wg.installed:
            if messagebox.askyesno("WireGuard Required", 
                "WireGuard is not installed. Install now?"):
                if self.wg.install():
                    messagebox.showinfo("Success", "WireGuard installed!")
                    self.log("✅ WireGuard installed")
                else:
                    messagebox.showerror("Error", "Failed to install WireGuard")
                    return
            else:
                return
        
        if self.is_sharing:
            self._stop_sharing()
        else:
            self._start_sharing()
    
    def _start_sharing(self):
        self.status_var.set("Starting sharing...")
        self.share_btn.config(text="Starting...", state=DISABLED)
        
        def run():
            try:
                private_key, public_key = self.wg.generate_keys()
                interface_name = f"MeshShare_{self.user.username}"
                tun_suffix = abs(hash(self.node_id)) % 250 + 1
                tun_ip = f"10.20.30.{tun_suffix}"
                
                config_path = self.wg.create_config(
                    interface_name,
                    private_key,
                    int(self.port_var.get() or 51820),
                    tun_ip
                )
                
                if self.wg.install_service(config_path, interface_name):
                    self.wg.start_service(interface_name)
                    time.sleep(3)
                    self.is_sharing = True
                    self.root.after(0, lambda: self.share_btn.config(
                        text="Stop Sharing", bg=self.colors["danger"], state=NORMAL
                    ))
                    self.root.after(0, lambda: self.sharing_status_var.set("● Sharing"))
                    self.root.after(0, lambda: self.status_var.set("Sharing active"))
                    self.root.after(0, lambda: self.status_indicator.config(fg=self.colors["online"]))
                    self._show_toast("Sharing Started", "Your internet is now being shared!", "success")
                    self.log("✅ Sharing started")
            except Exception as e:
                logger.error(f"Sharing start failed: {e}")
                self.root.after(0, lambda: self.share_btn.config(
                    text="Start Sharing", bg=self.colors["secondary"], state=NORMAL
                ))
                self.root.after(0, lambda: self.status_var.set(f"Error: {e}"))
                self.log(f"❌ Sharing failed: {e}")
        
        threading.Thread(target=run, daemon=True).start()
    
    def _stop_sharing(self):
        self.status_var.set("Stopping sharing...")
        try:
            interface_name = f"MeshShare_{self.user.username}"
            self.wg.stop_service(interface_name)
            self.is_sharing = False
            self.share_btn.config(text="Start Sharing", bg=self.colors["secondary"])
            self.sharing_status_var.set("● Offline")
            self.status_indicator.config(fg=self.colors["offline"])
            self.status_var.set("Sharing stopped")
            self._show_toast("Sharing Stopped", "Your internet is no longer being shared", "info")
            self.log("🛑 Sharing stopped")
        except Exception as e:
            logger.error(f"Sharing stop failed: {e}")
            self.status_var.set(f"Error stopping: {e}")
    
    # ============================================================
    # PEERS
    # ============================================================
    def _load_peers(self):
        if not self.user or not self.node_id:
            return
        
        self.peers_list.delete(0, END)
        result = self.api.get_nearby_nodes(self.node_id)
        
        if result and not result.get('error'):
            for node in result:
                if node.get('id') != self.node_id:
                    price = f"💰{node.get('price_per_gb', 0):.2f}/GB" if node.get('is_paid') else "🆓Free"
                    rating = f"⭐{node.get('rating', 0):.1f}"
                    text = f"{node.get('username', 'unknown')} | {node.get('city', '')} | {node.get('bandwidth_mbps', 0)}Mbps | {price} | {rating}"
                    self.peers_list.insert(END, text)
                    if not hasattr(self.peers_list, 'node_data'):
                        self.peers_list.node_data = {}
                    self.peers_list.node_data[text] = node
    
    def _on_peer_select(self, event):
        selection = self.peers_list.curselection()
        if selection:
            text = self.peers_list.get(selection[0])
            node_data = getattr(self.peers_list, 'node_data', {}).get(text)
            if node_data:
                self.selected_peer = node_data
    
    def _connect_to_selected_peer(self):
        if not self.selected_peer:
            messagebox.showinfo("Info", "Please select a peer first")
            return
        
        if self.is_connected:
            messagebox.showinfo("Info", "Already connected to a peer")
            return
        
        if not self.wg.installed:
            messagebox.showerror("Error", "WireGuard is not installed")
            return
        
        peer = self.selected_peer
        self.status_var.set(f"Connecting to {peer.get('username')}...")
        
        def run():
            try:
                interface_name = f"MeshShare_{self.user.username}_consumer"
                
                private_key, public_key = self.wg.generate_keys()
                tun_suffix = abs(hash(f"{self.node_id}-{peer['id']}")) % 250 + 1
                tun_ip = f"10.20.30.{tun_suffix}"
                
                config_path = self.wg.create_config(
                    interface_name,
                    private_key,
                    51821,
                    tun_ip
                )
                
                peer_tun_suffix = abs(hash(peer['id'])) % 250 + 1
                peer_tun_ip = f"10.20.30.{peer_tun_suffix}"
                
                self.wg.add_peer(
                    interface_name,
                    peer.get('wg_pub_key', ''),
                    peer.get('ip', ''),
                    peer.get('listen_port', 51820),
                    peer_tun_ip + "/32, 0.0.0.0/0"
                )
                
                if self.wg.install_service(config_path, interface_name):
                    self.wg.start_service(interface_name)
                    time.sleep(3)
                    
                    self.is_connected = True
                    self.connected_peers.add(peer['id'])
                    self.root.after(0, lambda: self.connection_status_var.set(
                        f"Connected to {peer.get('username')}"
                    ))
                    self.root.after(0, lambda: self.status_var.set(
                        f"Connected to {peer.get('username')}"
                    ))
                    self._show_toast("Connected", f"Connected to {peer.get('username')}", "success")
                    self.log(f"🔗 Connected to {peer.get('username')}")
            except Exception as e:
                logger.error(f"Connection failed: {e}")
                self.root.after(0, lambda: self.status_var.set(f"Connection failed: {e}"))
                self.log(f"❌ Connection failed: {e}")
        
        threading.Thread(target=run, daemon=True).start()
    
    def _disconnect_peer(self):
        if not self.is_connected:
            return
        
        self.status_var.set("Disconnecting...")
        try:
            interface_name = f"MeshShare_{self.user.username}_consumer"
            self.wg.stop_service(interface_name)
            self.is_connected = False
            self.connected_peers.clear()
            self.connection_status_var.set("Not connected")
            self.status_var.set("Disconnected")
            self._show_toast("Disconnected", "Disconnected from peer", "info")
            self.log("⛔ Disconnected from peer")
        except Exception as e:
            logger.error(f"Disconnect failed: {e}")
            self.status_var.set(f"Error disconnecting: {e}")
    
    # ============================================================
    # MARKETPLACE
    # ============================================================
    def _load_marketplace(self):
        for widget in self.post_widgets:
            widget.destroy()
        self.post_widgets.clear()
        
        filter_type = self.filter_var.get()
        result = self.api.get_posts(filter_type if filter_type != 'all' else None)
        
        if result and not result.get('error'):
            for post in result:
                self._add_post_widget(post)
    
    def _add_post_widget(self, post):
        colors = {'free': self.colors["success"], 'sell': self.colors["warning"], 
                  'buy': self.colors["info"]}
        
        card = self._create_card(self.posts_container)
        card.pack(fill=X, pady=5)
        self.post_widgets.append(card)
        
        header = Frame(card, bg=self.colors["card"])
        header.pack(fill=X, padx=15, pady=(10, 0))
        
        Label(header, text=f"👤 {post.get('username', 'unknown')}", 
              font=("Segoe UI", 12, "bold"), bg=self.colors["card"]).pack(side=LEFT)
        
        type_color = colors.get(post.get('post_type'), self.colors["text_light"])
        Label(header, text=post.get('post_type', 'free').upper(),
              font=("Segoe UI", 9), bg=type_color, fg="white",
              padx=8, pady=2).pack(side=LEFT, padx=10)
        
        if post.get('is_boosted'):
            Label(header, text="🚀 BOOSTED", font=("Segoe UI", 9),
                  bg=self.colors["warning"], fg="white", padx=8, pady=2).pack(side=LEFT, padx=5)
        
        Label(header, text=post.get('created_at', '').split('T')[0],
              font=("Segoe UI", 9), bg=self.colors["card"],
              fg=self.colors["text_light"]).pack(side=RIGHT)
        
        body = Frame(card, bg=self.colors["card"])
        body.pack(fill=X, padx=15, pady=(5, 0))
        
        Label(body, text=f"📍 {post.get('location', '')}",
              font=("Segoe UI", 10), bg=self.colors["card"]).pack(anchor=W)
        
        if post.get('description'):
            Label(body, text=post.get('description', ''),
                  font=("Segoe UI", 10), bg=self.colors["card"],
                  wraplength=500, justify=LEFT).pack(anchor=W)
        
        footer = Frame(card, bg=self.colors["card"])
        footer.pack(fill=X, padx=15, pady=(5, 10))
        
        info = f"⚡ {post.get('bandwidth_mbps', 0)} Mbps"
        if post.get('post_type') == 'sell':
            info += f" | 💰 {post.get('price_per_gb', 0):.2f} RWF/GB"
        elif post.get('post_type') == 'free':
            info += " | 🆓 Free"
        info += f" | 👁️ {post.get('views', 0)} views"
        
        Label(footer, text=info, font=("Segoe UI", 10),
              bg=self.colors["card"], fg=self.colors["text_light"]).pack(side=LEFT)
        
        Button(footer, text="Connect", font=("Segoe UI", 10),
               bg=self.colors["secondary"], fg="white", relief=FLAT,
               padx=15, pady=3,
               command=lambda: self._request_connection(post.get('id'))).pack(side=RIGHT)
    
    def _show_create_post(self):
        if not self.user:
            messagebox.showerror("Error", "Please login first")
            return
        
        dialog = Toplevel(self.root)
        dialog.title("Create Post")
        dialog.geometry("500x550")
        dialog.resizable(False, False)
        dialog.configure(bg=self.colors["bg"])
        dialog.transient(self.root)
        dialog.grab_set()
        
        main = Frame(dialog, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=30, pady=20)
        
        Label(main, text="📝 Create Post", font=("Segoe UI", 18, "bold"),
              bg=self.colors["bg"], fg=self.colors["primary"]).pack(pady=(0, 15))
        
        Label(main, text="Post Type", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        type_var = StringVar(value="free")
        type_frame = Frame(main, bg=self.colors["bg"])
        type_frame.pack(fill=X, pady=(0, 10))
        for t, label in [("free", "🆓 Free"), ("sell", "💰 Sell"), ("buy", "🛒 Buy")]:
            Radiobutton(type_frame, text=label, variable=type_var,
                       value=t, bg=self.colors["bg"], fg=self.colors["text"],
                       font=("Segoe UI", 10)).pack(side=LEFT, padx=5)
        
        Label(main, text="Price per GB (RWF)", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        price_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                           bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                           highlightthickness=1)
        price_entry.pack(fill=X, pady=(0, 10))
        price_entry.insert(0, "0")
        
        Label(main, text="Bandwidth (Mbps)", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        bandwidth_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                               bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                               highlightthickness=1)
        bandwidth_entry.pack(fill=X, pady=(0, 10))
        bandwidth_entry.insert(0, "10")
        
        Label(main, text="Location", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        location_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                              bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                              highlightthickness=1)
        location_entry.pack(fill=X, pady=(0, 10))
        location_entry.insert(0, self.user.location or "")
        
        Label(main, text="Description", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        desc_text = Text(main, font=("Segoe UI", 11), relief=FLAT,
                         bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                         highlightthickness=1, height=4)
        desc_text.pack(fill=X, pady=(0, 10))
        
        boost_var = BooleanVar(value=False)
        Checkbutton(main, text="🚀 Boost Post (10 GB)", variable=boost_var,
                   bg=self.colors["bg"], fg=self.colors["text"],
                   font=("Segoe UI", 10)).pack(anchor=W, pady=(0, 10))
        
        def do_create():
            post_type = type_var.get()
            price = float(price_entry.get() or 0)
            bandwidth = int(bandwidth_entry.get() or 10)
            location = location_entry.get().strip()
            description = desc_text.get(1.0, END).strip()
            
            if not location:
                messagebox.showerror("Error", "Please enter a location")
                return
            
            result = self.api.create_post(post_type, price, bandwidth, location, description)
            if result.get('error'):
                messagebox.showerror("Error", result.get('error'))
            else:
                if boost_var.get():
                    self.api.boost_post(result['id'])
                messagebox.showinfo("Success", "Post created!")
                dialog.destroy()
                self._load_marketplace()
                self._show_toast("Post Created", "Your post is now live!", "success")
        
        Button(main, text="Create Post", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=20, pady=8, command=do_create).pack(pady=10)
    
    def _request_connection(self, post_id):
        if not self.user:
            messagebox.showerror("Error", "Please login first")
            return
        
        result = self.api.request_connection(post_id)
        if result.get('error'):
            messagebox.showerror("Error", result.get('error'))
        else:
            messagebox.showinfo("Success", "Connection request sent!")
            self.status_var.set("Connection request sent")
            self._show_toast("Connection Request", "Request sent to provider", "info")
    
    # ============================================================
    # USAGE
    # ============================================================
    def _load_usage(self):
        result = self.api.get_usage_history()
        if result and not result.get('error'):
            for item in self.usage_tree.get_children():
                self.usage_tree.delete(item)
            
            total_sent = 0
            total_received = 0
            total_cost = 0
            
            for usage in result:
                sent = usage.get('bytes_sent', 0)
                received = usage.get('bytes_received', 0)
                cost = usage.get('cost', 0)
                sent_gb = sent / (1024**3)
                received_gb = received / (1024**3)
                
                self.usage_tree.insert("", END, values=(
                    usage.get('peer', 'unknown'),
                    "Sent" if usage.get('direction') == 'sent' else "Received",
                    f"{sent_gb:.3f} GB",
                    f"{received_gb:.3f} GB",
                    f"{cost:.2f}",
                    usage.get('status', 'active'),
                    f"{usage.get('duration', 0):.0f}s"
                ))
                
                total_sent += sent
                total_received += received
                total_cost += cost
            
            total_gb = (total_sent + total_received) / (1024**3)
            self.total_usage_label.config(text=f"{total_gb:.2f} GB")
            self.earnings_label.config(text=f"{total_cost:.2f} RWF")
            
            # Today
            today = datetime.now().date()
            today_sent = sum(u.get('bytes_sent', 0) for u in result 
                           if datetime.fromisoformat(u.get('start_time', '')).date() == today)
            self.today_usage_label.config(text=f"{today_sent/(1024**3):.2f} GB")
    
    # ============================================================
    # PAYMENTS
    # ============================================================
    def _show_buy_credits(self):
        if not self.user:
            messagebox.showerror("Error", "Please login first")
            return
        
        dialog = Toplevel(self.root)
        dialog.title("Buy Credits")
        dialog.geometry("450x450")
        dialog.resizable(False, False)
        dialog.configure(bg=self.colors["bg"])
        dialog.transient(self.root)
        dialog.grab_set()
        
        main = Frame(dialog, bg=self.colors["bg"])
        main.pack(fill=BOTH, expand=True, padx=30, pady=20)
        
        Label(main, text="💳 Buy Credits", font=("Segoe UI", 18, "bold"),
              bg=self.colors["bg"], fg=self.colors["primary"]).pack(pady=(0, 10))
        
        Label(main, text=f"Current Balance: {self.user.credits:.2f} GB",
              font=("Segoe UI", 12, "bold"), bg=self.colors["bg"]).pack(pady=(0, 15))
        
        Label(main, text="Phone Number (MTN MoMo)", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        phone_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                           bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                           highlightthickness=1)
        phone_entry.pack(fill=X, pady=(0, 10))
        phone_entry.insert(0, self.user.phone or "")
        
        Label(main, text="Amount (RWF)", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        amount_var = StringVar(value="500")
        amount_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                            bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                            highlightthickness=1, textvariable=amount_var)
        amount_entry.pack(fill=X, pady=(0, 10))
        
        quick_frame = Frame(main, bg=self.colors["bg"])
        quick_frame.pack(fill=X, pady=(0, 10))
        for amt in [200, 500, 1000, 2000, 5000]:
            Button(quick_frame, text=f"{amt} RWF", font=("Segoe UI", 9),
                   bg=self.colors["card"], relief=FLAT,
                   command=lambda a=amt: amount_var.set(str(a))).pack(side=LEFT, padx=2)
        
        Label(main, text="Discount Code", font=("Segoe UI", 10),
              bg=self.colors["bg"], anchor=W).pack(fill=X, pady=(0, 2))
        discount_entry = Entry(main, font=("Segoe UI", 11), relief=FLAT,
                              bg=self.colors["input_bg"], fg=self.colors["input_fg"],
                              highlightthickness=1)
        discount_entry.pack(fill=X, pady=(0, 10))
        
        Label(main, text="💡 500 RWF = 1 GB", font=("Segoe UI", 9),
              bg=self.colors["bg"], fg=self.colors["text_light"]).pack()
        
        def do_payment():
            phone = phone_entry.get().strip()
            amount = float(amount_var.get() or 0)
            discount = discount_entry.get().strip()
            
            if not phone:
                messagebox.showerror("Error", "Please enter phone number")
                return
            
            if amount < 100:
                messagebox.showerror("Error", "Minimum amount is 100 RWF")
                return
            
            self.status_var.set("Initiating payment...")
            result = self.api.initiate_momo_payment(phone, amount, discount)
            
            if result.get('error'):
                messagebox.showerror("Payment Failed", result.get('error'))
                self.status_var.set("Payment failed")
            else:
                messagebox.showinfo("Success", 
                    f"Payment request sent to {phone}.\nPlease check your phone to confirm.")
                self.status_var.set("Payment initiated")
                self._show_toast("Payment", "Payment request sent!", "success")
                dialog.destroy()
                self._load_user_profile()
        
        Button(main, text="Pay with MTN MoMo", font=("Segoe UI", 10),
               bg=self.colors["success"], fg="white", relief=FLAT,
               padx=20, pady=10, command=do_payment).pack(pady=10)
    
    # ============================================================
    # SETTINGS
    # ============================================================
    def _save_settings(self):
        self.config['auto_start'] = self.auto_start_var.get()
        self.config['auto_connect'] = self.auto_connect_var.get()
        self.config['notifications'] = self.notifications_var.get()
        self.config['listen_port'] = self.port_var.get()
        self.config['bandwidth'] = self.bandwidth_var.get()
        self._save_config()
        self.status_var.set("Settings saved")
        self._show_toast("Settings Saved", "Your settings have been saved", "success")
    
    # ============================================================
    # REFRESH
    # ============================================================
    def _refresh_all(self):
        if self.user and self.api.token:
            self._load_user_profile()
            self._load_peers()
            self._load_marketplace()
            self._load_usage()
            self.status_var.set("Refreshed")
            self._show_toast("Refreshed", "All data updated", "info", 2000)
    
    # ============================================================
    # TOAST NOTIFICATIONS
    # ============================================================
    def _show_toast(self, title: str, message: str, type: str = "info", duration: int = 3000):
        if not self.config.get('notifications', True):
            return
        
        colors = {
            "info": "#00695c",
            "success": "#2e7d32",
            "warning": "#f57f17",
            "error": "#c62828"
        }
        
        toast = Toplevel(self.root)
        toast.overrideredirect(True)
        toast.configure(bg=colors.get(type, colors["info"]))
        
        width = 350
        height = 70
        x = self.root.winfo_screenwidth() - width - 20
        y = self.root.winfo_screenheight() - height - 60
        toast.geometry(f"{width}x{height}+{x}+{y}")
        
        frame = Frame(toast, bg=colors.get(type, colors["info"]))
        frame.pack(fill=BOTH, expand=True, padx=10, pady=10)
        
        Label(frame, text=title, font=("Segoe UI", 11, "bold"),
              bg=colors.get(type, colors["info"]), fg="white").pack(anchor=W)
        Label(frame, text=message, font=("Segoe UI", 10),
              bg=colors.get(type, colors["info"]), fg="white").pack(anchor=W)
        
        toast.after(duration, toast.destroy)
        toast.bind("<Button-1>", lambda e: toast.destroy())
    
    # ============================================================
    # LOGGING
    # ============================================================
    def log(self, message):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.root.after(0, lambda: self.log_text.insert(END, f"[{timestamp}] {message}\n"))
        self.root.after(0, lambda: self.log_text.see(END))
        logger.info(message)
    
    # ============================================================
    # BACKGROUND UPDATER
    # ============================================================
    def _start_updater(self):
        if self.update_running:
            return
        self.update_running = True
        
        def update_loop():
            while self.update_running:
                time.sleep(30)
                try:
                    if self.user and self.api.token:
                        # Update balance
                        result = self.api.get_credits(use_cache=False)
                        if result and not result.get('error'):
                            credits = result.get('credits', 0)
                            self.user.credits = credits
                            self.balance_var.set(f"{credits:.2f} GB")
                        
                        # Load peers and marketplace
                        self.root.after(0, self._load_peers)
                        self.root.after(0, self._load_marketplace)
                        self.root.after(0, self._load_usage)
                except Exception as e:
                    logger.error(f"Update loop error: {e}")
        
        threading.Thread(target=update_loop, daemon=True).start()
    
    # ============================================================
    # WIREGUARD CHECK
    # ============================================================
    def _check_wireguard(self):
        if self.wg.installed:
            self.log("✅ WireGuard is installed")
        else:
            self.log("⚠️ WireGuard not installed")
            if messagebox.askyesno("WireGuard Required",
                "WireGuard is required for MeshShare.\nInstall now?"):
                if self.wg.install():
                    messagebox.showinfo("Success", "WireGuard installed!")
                    self.log("✅ WireGuard installed")
                else:
                    self.log("❌ WireGuard installation failed")
                    messagebox.showerror("Error", 
                        "Failed to install WireGuard.\nPlease install manually from wireguard.com")
    
    # ============================================================
    # HELPERS
    # ============================================================
    def _open_docs(self):
        webbrowser.open("https://github.com/yourusername/meshshare/wiki")
    
    def _show_about(self):
        messagebox.showinfo("About MeshShare", 
            f"🌐 MeshShare v{VERSION}\n\n"
            "Internet Sharing Anywhere\n"
            "Share your internet with anyone in your country\n\n"
            "Made with ❤️ for Rwanda\n\n"
            "Features:\n"
            "• Share internet with anyone\n"
            "• Buy credits with MTN MoMo\n"
            "• Earn credits by sharing\n"
            "• Friend system\n"
            "• Groups\n"
            "• Chat\n"
            "• And much more!")
    
    # ============================================================
    # ON CLOSING
    # ============================================================
    def _on_closing(self):
        if self.is_sharing or self.is_connected:
            if not messagebox.askyesno("Confirm Exit",
                "You are currently sharing or connected. Exit anyway?"):
                return
        
        self.update_running = False
        if self.is_sharing:
            self._stop_sharing()
        if self.is_connected:
            self._disconnect_peer()
        
        self.config['last_exit'] = datetime.now().isoformat()
        self._save_config()
        self.root.destroy()
        sys.exit(0)

# ============================================================
# MAIN
# ============================================================
def main():
    root = Tk()
    app = MeshShareApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()