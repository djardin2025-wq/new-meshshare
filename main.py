#!/usr/bin/env python3
"""
MeshShare Backend v5.0 - Complete Production Server
All Features: JWT Auth, Payments, Social, Analytics, Admin
"""

import os
import sys
import base64
import uuid
import hashlib
import hmac
import secrets
import re
import json
import threading
import time
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
from functools import wraps
from typing import Dict, List, Optional, Any, Tuple
from collections import defaultdict
from dataclasses import dataclass, asdict

# Flask and extensions
from flask import (
    Flask, request, jsonify, render_template, redirect, 
    url_for, flash, session, g, send_from_directory
)
from flask_cors import CORS
from flask_login import LoginManager, login_user, logout_user, 
                         login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func, and_, or_, desc, text, distinct
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        logging.FileHandler('meshshare.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ============================================================
# CONFIGURATION
# ============================================================

class Config:
    # App config
    SECRET_KEY = os.environ.get('SECRET_KEY', secrets.token_hex(32))
    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY', secrets.token_hex(32))
    JWT_EXPIRATION = timedelta(hours=24)
    REFRESH_TOKEN_EXPIRATION = timedelta(days=30)
    
    # Database
    DATABASE_URL = os.environ.get('DATABASE_URL', 'sqlite:///meshshare.db')
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Email
    EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com')
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', 587))
    EMAIL_USER = os.environ.get('EMAIL_USER', '')
    EMAIL_PASSWORD = os.environ.get('EMAIL_PASSWORD', '')
    EMAIL_FROM = os.environ.get('EMAIL_FROM', 'noreply@meshshare.com')
    
    # MTN MoMo
    MOMO_PRIMARY_KEY = os.environ.get('MOMO_PRIMARY_KEY', '')
    MOMO_SECONDARY_KEY = os.environ.get('MOMO_SECONDARY_KEY', '')
    MOMO_API_URL = os.environ.get('MOMO_API_URL', 'https://sandbox.momodeveloper.mtn.com')
    MOMO_CALLBACK_URL = os.environ.get('MOMO_CALLBACK_URL', '')
    
    # Credits
    CREDITS_PER_RWF = 1 / 500
    REFERRAL_REWARD = 5.0  # GB
    POST_BOOST_COST = 10.0  # GB
    
    # Rate limits
    RATE_LIMIT_DEFAULT = "200 per day, 50 per hour"
    RATE_LIMIT_LOGIN = "10 per minute"
    RATE_LIMIT_REGISTER = "5 per hour"
    RATE_LIMIT_PAYMENT = "5 per hour"

# ============================================================
# APP INITIALIZATION
# ============================================================

app = Flask(__name__)
app.config.from_object(Config)

# Proxy fix for HTTPS
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Database
db = SQLAlchemy(app)

# CORS
CORS(app, resources={
    r"/api/*": {
        "origins": ["*"],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"]
    }
})

# Rate Limiter
limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=[Config.RATE_LIMIT_DEFAULT],
    storage_uri="memory://"
)

# Login Manager
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ============================================================
# DATABASE MODELS
# ============================================================

class User(db.Model, UserMixin):
    """User model - complete with all fields"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    email = db.Column(db.String(120), unique=True)
    phone = db.Column(db.String(20), unique=True)
    location = db.Column(db.String(100))
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_active = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Credits and reputation
    credits = db.Column(db.Float, default=0.0)
    rating = db.Column(db.Float, default=0.0)
    total_ratings = db.Column(db.Integer, default=0)
    
    # Account status
    is_active = db.Column(db.Boolean, default=True)
    is_verified = db.Column(db.Boolean, default=False)
    is_admin = db.Column(db.Boolean, default=False)
    
    # Verification tokens
    verification_token = db.Column(db.String(100), nullable=True)
    reset_token = db.Column(db.String(100), nullable=True)
    reset_token_expiry = db.Column(db.DateTime, nullable=True)
    
    # Referral system
    referral_code = db.Column(db.String(20), unique=True)
    referred_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    referral_earnings = db.Column(db.Float, default=0.0)
    
    # Relationships
    nodes = db.relationship('Node', backref='owner', lazy=True)
    posts = db.relationship('Post', backref='user', lazy=True)
    notifications = db.relationship('Notification', backref='user', lazy=True)
    audit_logs = db.relationship('AuditLog', backref='user', lazy=True)
    devices = db.relationship('Device', backref='user', lazy=True)
    sessions = db.relationship('Session', backref='user', lazy=True)
    
    def __repr__(self):
        return f'<User {self.username}>'

class Node(db.Model):
    """Node model - for network nodes"""
    __tablename__ = 'nodes'
    
    id = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    ip = db.Column(db.String(45))
    wg_pub_key = db.Column(db.String(128))
    listen_port = db.Column(db.Integer, default=51820)
    bandwidth_mbps = db.Column(db.Integer, default=10)
    country = db.Column(db.String(2))
    city = db.Column(db.String(100))
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    is_paid = db.Column(db.Boolean, default=False)
    price_per_gb = db.Column(db.Float, default=0.0)
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)
    is_online = db.Column(db.Boolean, default=False)
    uptime_seconds = db.Column(db.Integer, default=0)
    total_shared_gb = db.Column(db.Float, default=0.0)
    total_earned = db.Column(db.Float, default=0.0)
    daily_quota_gb = db.Column(db.Float, default=0.0)
    monthly_quota_gb = db.Column(db.Float, default=0.0)

class Post(db.Model):
    """Post model - marketplace posts"""
    __tablename__ = 'posts'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    post_type = db.Column(db.String(20), nullable=False)  # 'sell', 'buy', 'free'
    price_per_gb = db.Column(db.Float, default=0.0)
    bandwidth_mbps = db.Column(db.Integer, default=10)
    location = db.Column(db.String(100))
    description = db.Column(db.Text)
    status = db.Column(db.String(20), default='active')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, default=lambda: datetime.utcnow() + timedelta(days=7))
    views = db.Column(db.Integer, default=0)
    shares = db.Column(db.Integer, default=0)
    is_boosted = db.Column(db.Boolean, default=False)
    boost_expires_at = db.Column(db.DateTime, nullable=True)
    
    # Relationships
    connections = db.relationship('Connection', backref='post', lazy=True)
    comments = db.relationship('Comment', backref='post', lazy=True)
    reactions = db.relationship('Reaction', backref='post', lazy=True)

class Connection(db.Model):
    """Connection model - between users"""
    __tablename__ = 'connections'
    
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.id'), nullable=False)
    buyer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    provider_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    ended_at = db.Column(db.DateTime)
    usage_sent = db.Column(db.BigInteger, default=0)
    usage_received = db.Column(db.BigInteger, default=0)
    cost = db.Column(db.Float, default=0.0)
    bandwidth_used = db.Column(db.Float, default=0.0)
    qos_level = db.Column(db.Integer, default=1)  # 1-5
    rating = db.Column(db.Integer, nullable=True)
    review = db.Column(db.Text, nullable=True)

class Usage(db.Model):
    """Usage model - bandwidth tracking"""
    __tablename__ = 'usage'
    
    id = db.Column(db.Integer, primary_key=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    connection_id = db.Column(db.Integer, db.ForeignKey('connections.id'), nullable=True)
    bytes_sent = db.Column(db.BigInteger, default=0)
    bytes_received = db.Column(db.BigInteger, default=0)
    start_time = db.Column(db.DateTime, default=datetime.utcnow)
    end_time = db.Column(db.DateTime)
    cost = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default='active')
    daily_usage = db.Column(db.Float, default=0.0)
    monthly_usage = db.Column(db.Float, default=0.0)

class Friendship(db.Model):
    """Friendship model - user connections"""
    __tablename__ = 'friendships'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    friend_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

class CreditPurchase(db.Model):
    """Credit purchase model"""
    __tablename__ = 'credit_purchases'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    currency = db.Column(db.String(10), default='RWF')
    credits_added = db.Column(db.Float, nullable=False)
    transaction_ref = db.Column(db.String(100), unique=True)
    momo_transaction_id = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    status = db.Column(db.String(20), default='pending')
    payment_method = db.Column(db.String(20), default='momo')
    discount_code = db.Column(db.String(50), nullable=True)
    discount_amount = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime)

class Notification(db.Model):
    """Notification model"""
    __tablename__ = 'notifications'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    title = db.Column(db.String(200))
    message = db.Column(db.Text)
    type = db.Column(db.String(50), default='general')
    read = db.Column(db.Boolean, default=False)
    data = db.Column(db.JSON, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class AuditLog(db.Model):
    """Audit log model"""
    __tablename__ = 'audit_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    action = db.Column(db.String(100), nullable=False)
    details = db.Column(db.JSON, nullable=True)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Device(db.Model):
    """Device model - for multi-device support"""
    __tablename__ = 'devices'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    device_id = db.Column(db.String(100), unique=True)
    device_name = db.Column(db.String(100))
    device_type = db.Column(db.String(50))  # 'web', 'mobile', 'desktop'
    os = db.Column(db.String(50))
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)
    is_trusted = db.Column(db.Boolean, default=False)
    is_active = db.Column(db.Boolean, default=True)

class Session(db.Model):
    """Session model - JWT sessions"""
    __tablename__ = 'sessions'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    session_token = db.Column(db.String(200), unique=True)
    refresh_token = db.Column(db.String(200), unique=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    ip_address = db.Column(db.String(45))
    user_agent = db.Column(db.String(200))

class Blacklist(db.Model):
    """Blacklist model - for IPs, users, nodes"""
    __tablename__ = 'blacklist'
    
    id = db.Column(db.Integer, primary_key=True)
    type = db.Column(db.String(20))  # 'ip', 'user', 'node'
    value = db.Column(db.String(100), unique=True)
    reason = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)

class Transaction(db.Model):
    """Transaction model - financial transactions"""
    __tablename__ = 'transactions'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    type = db.Column(db.String(20))  # 'credit', 'debit', 'referral', 'refund'
    amount = db.Column(db.Float, nullable=False)
    description = db.Column(db.String(200))
    reference = db.Column(db.String(100), unique=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='completed')

class Report(db.Model):
    """Report model - for abuse reports"""
    __tablename__ = 'reports'
    
    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    reported_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.id'), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

class Message(db.Model):
    """Message model - chat messages"""
    __tablename__ = 'messages'
    
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    read_at = db.Column(db.DateTime, nullable=True)

class Comment(db.Model):
    """Comment model - post comments"""
    __tablename__ = 'comments'
    
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)

class Reaction(db.Model):
    """Reaction model - post reactions"""
    __tablename__ = 'reactions'
    
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    type = db.Column(db.String(20))  # 'like', 'thank', 'helpful'
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('post_id', 'user_id', name='unique_reaction'),)

class Group(db.Model):
    """Group model - user groups"""
    __tablename__ = 'groups'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_public = db.Column(db.Boolean, default=True)
    max_members = db.Column(db.Integer, default=50)

class GroupMember(db.Model):
    """Group member model"""
    __tablename__ = 'group_members'
    
    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    role = db.Column(db.String(20), default='member')
    joined_at = db.Column(db.DateTime, default=datetime.utcnow)

class Promotion(db.Model):
    """Promotion model - discounts"""
    __tablename__ = 'promotions'
    
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True)
    discount_percent = db.Column(db.Float, default=0)
    discount_amount = db.Column(db.Float, default=0)
    max_uses = db.Column(db.Integer, default=0)
    used_count = db.Column(db.Integer, default=0)
    expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Referral(db.Model):
    """Referral model - referral tracking"""
    __tablename__ = 'referrals'
    
    id = db.Column(db.Integer, primary_key=True)
    referrer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    referred_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    reward_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default='pending')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)

# ============================================================
# CREATE TABLES
# ============================================================

with app.app_context():
    db.create_all()

# ============================================================
# JWT HELPERS
# ============================================================

def generate_jwt(user_id: int) -> Tuple[str, str, datetime, datetime]:
    """Generate JWT token pair"""
    expiration = datetime.utcnow() + Config.JWT_EXPIRATION
    refresh_expiration = datetime.utcnow() + Config.REFRESH_TOKEN_EXPIRATION
    
    token = jwt.encode({
        'user_id': user_id,
        'exp': expiration,
        'type': 'access'
    }, Config.JWT_SECRET_KEY, algorithm='HS256')
    
    refresh_token = jwt.encode({
        'user_id': user_id,
        'exp': refresh_expiration,
        'type': 'refresh'
    }, Config.JWT_SECRET_KEY, algorithm='HS256')
    
    return token, refresh_token, expiration, refresh_expiration

def verify_jwt(token: str) -> Optional[int]:
    """Verify JWT token and return user_id"""
    try:
        payload = jwt.decode(token, Config.JWT_SECRET_KEY, algorithms=['HS256'])
        return payload.get('user_id')
    except (ExpiredSignatureError, InvalidTokenError):
        return None

def jwt_required(f):
    """Decorator for JWT authentication"""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get('Authorization')
        if not auth_header or not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Missing or invalid token'}), 401
        
        token = auth_header.split(' ')[1]
        user_id = verify_jwt(token)
        if not user_id:
            return jsonify({'error': 'Invalid or expired token'}), 401
        
        user = User.query.get(user_id)
        if not user or not user.is_active:
            return jsonify({'error': 'User not found or inactive'}), 401
        
        g.current_user = user
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    """Decorator for admin access"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not hasattr(g, 'current_user') or not g.current_user.is_admin:
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated

# ============================================================
# EMAIL HELPERS
# ============================================================

def send_email(to_email: str, subject: str, body: str, html_body: str = None) -> bool:
    """Send email using SMTP"""
    if not Config.EMAIL_USER or not Config.EMAIL_PASSWORD:
        logger.warning("Email not configured. Skipping send.")
        return False
    
    try:
        msg = MIMEMultipart('alternative')
        msg['From'] = Config.EMAIL_FROM
        msg['To'] = to_email
        msg['Subject'] = subject
        
        part1 = MIMEText(body, 'plain')
        msg.attach(part1)
        
        if html_body:
            part2 = MIMEText(html_body, 'html')
            msg.attach(part2)
        
        server = smtplib.SMTP(Config.EMAIL_HOST, Config.EMAIL_PORT)
        server.starttls()
        server.login(Config.EMAIL_USER, Config.EMAIL_PASSWORD)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        logger.error(f"Email send failed: {e}")
        return False

def send_verification_email(user: User) -> bool:
    """Send email verification link"""
    token = secrets.token_urlsafe(32)
    user.verification_token = token
    db.session.commit()
    
    verify_url = f"{request.host_url}api/verify-email?token={token}"
    body = f"""Welcome to MeshShare!

Please verify your email address by clicking the link below:
{verify_url}

If you didn't create an account with MeshShare, please ignore this email.

Best regards,
The MeshShare Team"""
    
    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
        <h2 style="color: #1a237e;">Welcome to MeshShare!</h2>
        <p>Please verify your email address by clicking the link below:</p>
        <p><a href="{verify_url}" style="background: #1a237e; color: white; padding: 10px 20px; text-decoration: none; border-radius: 5px;">Verify Email</a></p>
        <p>If you didn't create an account with MeshShare, please ignore this email.</p>
        <hr>
        <p style="color: #666; font-size: 12px;">Best regards,<br>The MeshShare Team</p>
    </div>
    """
    
    return send_email(user.email, "Verify Your MeshShare Account", body, html_body)

def send_reset_password_email(user: User) -> bool:
    """Send password reset link"""
    token = secrets.token_urlsafe(32)
    user.reset_token = token
    user.reset_token_expiry = datetime.utcnow() + timedelta(hours=24)
    db.session.commit()
    
    reset_url = f"{request.host_url}reset-password?token={token}"
    body = f"""Password Reset Request

Click the link below to reset your password:
{reset_url}

This link will expire in 24 hours.

If you didn't request a password reset, please ignore this email.

Best regards,
The MeshShare Team"""
    
    return send_email(user.email, "Reset Your MeshShare Password", body)

# ============================================================
# NOTIFICATION HELPERS
# ============================================================

def notify_user(user_id: int, title: str, message: str, type: str = 'general', data: dict = None):
    """Create notification for user"""
    notification = Notification(
        user_id=user_id,
        title=title,
        message=message,
        type=type,
        data=data
    )
    db.session.add(notification)
    db.session.commit()
    
    # Send push notification if device exists
    devices = Device.query.filter_by(user_id=user_id, is_active=True).all()
    for device in devices:
        # TODO: Implement push notification
        pass

def log_audit(user_id: int, action: str, details: dict = None):
    """Log user action"""
    audit = AuditLog(
        user_id=user_id,
        action=action,
        details=details,
        ip_address=request.remote_addr,
        user_agent=request.headers.get('User-Agent', '')
    )
    db.session.add(audit)
    db.session.commit()

# ============================================================
# MTN MOMO HELPERS
# ============================================================

def get_momo_access_token():
    """Get MTN MoMo access token"""
    try:
        auth_url = f"{Config.MOMO_API_URL}/collection/token/"
        auth_string = f"{Config.MOMO_PRIMARY_KEY}:{Config.MOMO_SECONDARY_KEY}"
        encoded_auth = base64.b64encode(auth_string.encode()).decode()
        headers = {"Authorization": f"Basic {encoded_auth}", "Content-Type": "application/json"}
        response = requests.post(auth_url, headers=headers, timeout=10)
        if response.status_code == 200:
            return response.json().get('access_token')
        logger.error(f"MoMo auth failed: {response.text}")
        return None
    except Exception as e:
        logger.error(f"MoMo auth error: {e}")
        return None

def initiate_momo_payment(phone: str, amount: float, tx_ref: str) -> Tuple[bool, str]:
    """Initiate MTN MoMo payment"""
    access_token = get_momo_access_token()
    if not access_token:
        return False, "Failed to authenticate with MTN"
    
    payload = {
        "amount": str(amount),
        "currency": "RWF",
        "externalId": tx_ref,
        "payer": {"partyIdType": "MSISDN", "partyId": phone},
        "payerMessage": "Buy MeshShare credits",
        "payeeNote": "Add credits to your account"
    }
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Reference-Id": tx_ref,
        "X-Target-Environment": "sandbox",
        "Content-Type": "application/json"
    }
    try:
        response = requests.post(
            f"{Config.MOMO_API_URL}/collection/v1_0/requesttopay",
            json=payload,
            headers=headers,
            timeout=10
        )
        if response.status_code in [200, 201, 202]:
            return True, "Payment request sent"
        return False, f"Payment initiation failed: {response.text}"
    except Exception as e:
        return False, f"Error: {str(e)}"

def verify_momo_payment(transaction_id: str) -> Tuple[bool, str]:
    """Verify MTN MoMo payment"""
    access_token = get_momo_access_token()
    if not access_token:
        return False, "Failed to authenticate"
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Target-Environment": "sandbox"
    }
    try:
        response = requests.get(
            f"{Config.MOMO_API_URL}/collection/v1_0/requesttopay/{transaction_id}",
            headers=headers,
            timeout=10
        )
        if response.status_code == 200:
            data = response.json()
            if data.get('status') == 'SUCCESSFUL':
                return True, "Payment successful"
            return False, f"Payment status: {data.get('status')}"
        return False, "Verification failed"
    except Exception as e:
        return False, f"Error: {str(e)}"

# ============================================================
# WEB ROUTES
# ============================================================

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        email = request.form.get('email', '')
        phone = request.form.get('phone', '')
        location = request.form.get('location', '')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists')
            return redirect(url_for('register'))
        
        hashed = generate_password_hash(password)
        user = User(
            username=username,
            password_hash=hashed,
            email=email,
            phone=phone,
            location=location,
            referral_code=secrets.token_hex(4).upper()
        )
        db.session.add(user)
        db.session.commit()
        
        if email:
            send_verification_email(user)
        
        flash('Account created! Please check your email for verification.')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            user.last_active = datetime.utcnow()
            db.session.commit()
            return redirect(url_for('dashboard'))
        flash('Invalid credentials')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('home'))

@app.route('/dashboard')
@login_required
def dashboard():
    node = Node.query.filter_by(user_id=current_user.id).first()
    online_nodes = Node.query.filter(Node.is_online == True, Node.user_id != current_user.id).all()
    
    friendships = Friendship.query.filter(
        or_(Friendship.user_id == current_user.id, Friendship.friend_id == current_user.id),
        Friendship.status == 'accepted'
    ).all()
    
    friend_ids = []
    for f in friendships:
        friend_ids.append(f.friend_id if f.user_id == current_user.id else f.user_id)
    
    friend_nodes = Node.query.filter(Node.user_id.in_(friend_ids), Node.is_online == True).all()
    
    usage_history = []
    sent_usage = Usage.query.filter_by(from_user_id=current_user.id).all()
    received_usage = Usage.query.filter_by(to_user_id=current_user.id).all()
    
    for u in sent_usage:
        peer = User.query.get(u.to_user_id)
        usage_history.append({
            'direction': 'sent',
            'peer': peer.username if peer else 'unknown',
            'bytes_sent': u.bytes_sent,
            'bytes_received': u.bytes_received,
            'cost': u.cost,
            'status': u.status,
            'start_time': u.start_time
        })
    for u in received_usage:
        peer = User.query.get(u.from_user_id)
        usage_history.append({
            'direction': 'received',
            'peer': peer.username if peer else 'unknown',
            'bytes_sent': u.bytes_sent,
            'bytes_received': u.bytes_received,
            'cost': u.cost,
            'status': u.status,
            'start_time': u.start_time
        })
    usage_history.sort(key=lambda x: x['start_time'], reverse=True)
    
    my_posts = Post.query.filter_by(user_id=current_user.id, status='active').all()
    posts = Post.query.filter(Post.status == 'active', Post.user_id != current_user.id).order_by(Post.created_at.desc()).all()
    
    notifications = Notification.query.filter_by(user_id=current_user.id, read=False).order_by(Notification.created_at.desc()).limit(10).all()
    
    total_shared = Usage.query.filter_by(from_user_id=current_user.id).filter(Usage.status == 'completed').all()
    total_gb_shared = sum((u.bytes_sent + u.bytes_received) / (1024**3) for u in total_shared)
    
    return render_template('dashboard.html',
                           node=node,
                           online_nodes=online_nodes,
                           friends=friend_nodes,
                           usage_history=usage_history,
                           my_posts=my_posts,
                           posts=posts,
                           notifications=notifications,
                           total_shared_gb=total_gb_shared)

@app.route('/create-post', methods=['POST'])
@login_required
def create_post():
    post_type = request.form['post_type']
    price_per_gb = float(request.form.get('price_per_gb', 0))
    bandwidth = int(request.form.get('bandwidth', 10))
    location = request.form.get('location', current_user.location or '')
    description = request.form.get('description', '')
    
    post = Post(
        user_id=current_user.id,
        post_type=post_type,
        price_per_gb=price_per_gb,
        bandwidth_mbps=bandwidth,
        location=location,
        description=description
    )
    db.session.add(post)
    db.session.commit()
    
    flash('Post created successfully!')
    return redirect(url_for('dashboard'))

@app.route('/connect/<int:post_id>', methods=['POST'])
@login_required
def connect_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.user_id == current_user.id:
        flash('Cannot connect to your own post')
        return redirect(url_for('dashboard'))
    
    existing = Connection.query.filter_by(post_id=post_id, buyer_id=current_user.id).filter(
        Connection.status.in_(['pending', 'active'])).first()
    if existing:
        flash('Already connected or pending request')
        return redirect(url_for('dashboard'))
    
    conn = Connection(
        post_id=post_id,
        buyer_id=current_user.id,
        provider_id=post.user_id,
        status='pending'
    )
    db.session.add(conn)
    db.session.commit()
    
    flash('Connection initiated. Waiting for provider to accept.')
    return redirect(url_for('dashboard'))

@app.route('/buy_credits', methods=['GET'])
@login_required
def buy_credits():
    return render_template('buy_credits.html')

@app.route('/initiate-momo-payment', methods=['POST'])
@login_required
def initiate_momo_payment_route():
    phone = request.form.get('phone')
    amount = float(request.form.get('amount', 0))
    
    if not phone or amount < 100:
        flash('Invalid phone or amount (minimum 100 RWF)')
        return redirect(url_for('buy_credits'))
    
    phone = phone.replace(' ', '').replace('-', '')
    if phone.startswith('0'):
        phone = '250' + phone[1:]
    elif not phone.startswith('250'):
        phone = '250' + phone
    
    credits = amount / Config.CREDITS_PER_RWF
    tx_ref = f"mesh-{current_user.id}-{secrets.token_hex(8)}"
    
    purchase = CreditPurchase(
        user_id=current_user.id,
        amount=amount,
        currency='RWF',
        credits_added=credits,
        transaction_ref=tx_ref,
        phone=phone,
        status='pending'
    )
    db.session.add(purchase)
    db.session.commit()
    
    success, message = initiate_momo_payment(phone, amount, tx_ref)
    if success:
        flash(f'Payment request sent to {phone}. Please check your phone and confirm.')
        return redirect(url_for('payment_status', tx_ref=tx_ref))
    else:
        purchase.status = 'failed'
        db.session.commit()
        flash(f'Error: {message}')
        return redirect(url_for('buy_credits'))

@app.route('/payment-status/<tx_ref>')
@login_required
def payment_status(tx_ref):
    purchase = CreditPurchase.query.filter_by(transaction_ref=tx_ref).first()
    return render_template('payment_status.html', purchase=purchase)

@app.route('/payment-callback')
def payment_callback():
    status = request.args.get('status')
    tx_ref = request.args.get('external_id')
    transaction_id = request.args.get('transaction_id')
    
    if not tx_ref:
        flash('Missing transaction reference')
        return redirect(url_for('dashboard'))
    
    purchase = CreditPurchase.query.filter_by(transaction_ref=tx_ref).first()
    if not purchase:
        flash('Transaction not found')
        return redirect(url_for('dashboard'))
    
    if status == 'successful':
        verified, message = verify_momo_payment(transaction_id)
        if verified:
            user = User.query.get(purchase.user_id)
            user.credits += purchase.credits_added
            purchase.status = 'success'
            purchase.momo_transaction_id = transaction_id
            purchase.completed_at = datetime.utcnow()
            db.session.commit()
            flash(f'Payment successful! Added {purchase.credits_added:.2f} GB.')
        else:
            flash(f'Payment verification failed: {message}')
    else:
        flash(f'Payment status: {status}')
    
    return redirect(url_for('dashboard'))

@app.route('/webhook/mtn-momo', methods=['POST'])
def mtn_momo_webhook():
    data = request.get_json()
    if not data:
        return jsonify({'status': 'error'}), 400
    
    tx_ref = data.get('externalId')
    status = data.get('status')
    
    if tx_ref and status == 'SUCCESSFUL':
        purchase = CreditPurchase.query.filter_by(transaction_ref=tx_ref).first()
        if purchase and purchase.status == 'pending':
            user = User.query.get(purchase.user_id)
            user.credits += purchase.credits_added
            purchase.status = 'success'
            purchase.momo_transaction_id = data.get('transactionId')
            purchase.completed_at = datetime.utcnow()
            db.session.commit()
            return jsonify({'status': 'ok'}), 200
    
    return jsonify({'status': 'ignored'}), 200

# ============================================================
# API ROUTES - AUTHENTICATION
# ============================================================

@app.route('/api/login', methods=['POST'])
@limiter.limit(Config.RATE_LIMIT_LOGIN)
def api_login():
    """API Login with JWT"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing data'}), 400
    
    username = data.get('username')
    password = data.get('password')
    remember = data.get('remember', False)
    device_name = data.get('device_name', 'Unknown Device')
    
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    
    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password_hash, password):
        return jsonify({'error': 'Invalid credentials'}), 401
    
    if not user.is_active:
        return jsonify({'error': 'Account is deactivated'}), 403
    
    if not user.is_verified:
        return jsonify({'error': 'Email not verified. Please check your email.'}), 403
    
    # Generate JWT
    token, refresh_token, expires_at, _ = generate_jwt(user.id)
    
    # Save session
    session = Session(
        user_id=user.id,
        session_token=token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        ip_address=request.remote_addr,
        user_agent=request.headers.get('User-Agent', '')
    )
    db.session.add(session)
    
    # Save device
    device = Device.query.filter_by(user_id=user.id, device_name=device_name).first()
    if not device:
        device = Device(
            user_id=user.id,
            device_id=secrets.token_hex(16),
            device_name=device_name,
            device_type=data.get('device_type', 'web'),
            os=data.get('os', 'unknown')
        )
        db.session.add(device)
    device.last_seen = datetime.utcnow()
    device.is_active = True
    
    user.last_active = datetime.utcnow()
    db.session.commit()
    
    log_audit(user.id, 'login', {'ip': request.remote_addr})
    
    return jsonify({
        'token': token,
        'refresh_token': refresh_token,
        'expires_at': expires_at.isoformat(),
        'user_id': user.id,
        'username': user.username,
        'credits': user.credits,
        'rating': user.rating,
        'is_verified': user.is_verified,
        'is_admin': user.is_admin
    }), 200

@app.route('/api/refresh-token', methods=['POST'])
def api_refresh_token():
    """Refresh JWT token"""
    data = request.get_json()
    if not data or not data.get('refresh_token'):
        return jsonify({'error': 'Refresh token required'}), 400
    
    refresh_token = data['refresh_token']
    user_id = verify_jwt(refresh_token)
    if not user_id:
        return jsonify({'error': 'Invalid refresh token'}), 401
    
    session = Session.query.filter_by(refresh_token=refresh_token, is_active=True).first()
    if not session:
        return jsonify({'error': 'Session not found'}), 401
    
    user = User.query.get(user_id)
    if not user or not user.is_active:
        return jsonify({'error': 'User not found'}), 401
    
    token, new_refresh, expires_at, _ = generate_jwt(user.id)
    session.session_token = token
    session.refresh_token = new_refresh
    session.expires_at = expires_at
    db.session.commit()
    
    return jsonify({
        'token': token,
        'refresh_token': new_refresh,
        'expires_at': expires_at.isoformat()
    }), 200

@app.route('/api/register', methods=['POST'])
@limiter.limit(Config.RATE_LIMIT_REGISTER)
def api_register():
    """API Registration"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing data'}), 400
    
    username = data.get('username')
    password = data.get('password')
    email = data.get('email', '')
    phone = data.get('phone', '')
    location = data.get('location', '')
    latitude = data.get('latitude')
    longitude = data.get('longitude')
    referral_code = data.get('referral_code', '')
    
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    
    if len(username) < 3:
        return jsonify({'error': 'Username must be at least 3 characters'}), 400
    
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    
    if email and not re.match(r'^[^@]+@[^@]+\.[^@]+$', email):
        return jsonify({'error': 'Invalid email format'}), 400
    
    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'Username already exists'}), 400
    
    if email and User.query.filter_by(email=email).first():
        return jsonify({'error': 'Email already registered'}), 400
    
    if phone and User.query.filter_by(phone=phone).first():
        return jsonify({'error': 'Phone already registered'}), 400
    
    # Check referral
    referrer = None
    if referral_code:
        referrer = User.query.filter_by(referral_code=referral_code).first()
    
    hashed = generate_password_hash(password)
    user = User(
        username=username,
        password_hash=hashed,
        email=email,
        phone=phone,
        location=location,
        latitude=latitude,
        longitude=longitude,
        referral_code=secrets.token_hex(4).upper(),
        referred_by=referrer.id if referrer else None
    )
    db.session.add(user)
    db.session.commit()
    
    if email:
        send_verification_email(user)
    
    # Handle referral reward
    if referrer:
        referrer.credits += Config.REFERRAL_REWARD
        referrer.referral_earnings += Config.REFERRAL_REWARD
        referral = Referral(
            referrer_id=referrer.id,
            referred_id=user.id,
            reward_amount=Config.REFERRAL_REWARD,
            status='pending'
        )
        db.session.add(referral)
        db.session.commit()
        
        notify_user(referrer.id, "Referral Reward!",
                   f"You earned {Config.REFERRAL_REWARD} GB for referring {username}",
                   "referral")
    
    notify_user(user.id, "Welcome to MeshShare!", 
               "Start sharing your internet and earn credits!", "welcome")
    
    log_audit(user.id, 'register', {'ip': request.remote_addr})
    
    return jsonify({
        'id': user.id,
        'username': user.username,
        'message': 'Account created successfully. Please verify your email.'
    }), 201

@app.route('/api/verify-email', methods=['GET', 'POST'])
def api_verify_email():
    """Verify email address"""
    if request.method == 'GET':
        token = request.args.get('token')
        if not token:
            return jsonify({'error': 'Missing token'}), 400
        
        user = User.query.filter_by(verification_token=token).first()
        if not user:
            return jsonify({'error': 'Invalid token'}), 400
        
        user.is_verified = True
        user.verification_token = None
        db.session.commit()
        
        log_audit(user.id, 'verify_email', {'success': True})
        
        return jsonify({'message': 'Email verified successfully'}), 200
    
    # POST - Resend verification
    data = request.get_json()
    email = data.get('email')
    if not email:
        return jsonify({'error': 'Email required'}), 400
    
    user = User.query.filter_by(email=email).first()
    if not user:
        return jsonify({'error': 'User not found'}), 404
    
    if user.is_verified:
        return jsonify({'message': 'Email already verified'}), 400
    
    send_verification_email(user)
    return jsonify({'message': 'Verification email sent'}), 200

@app.route('/api/reset-password', methods=['POST'])
@limiter.limit("3 per hour")
def api_reset_password():
    """Request password reset"""
    data = request.get_json()
    email = data.get('email')
    
    if not email:
        return jsonify({'error': 'Email required'}), 400
    
    user = User.query.filter_by(email=email).first()
    if not user:
        return jsonify({'error': 'User not found'}), 404
    
    send_reset_password_email(user)
    return jsonify({'message': 'Password reset email sent'}), 200

@app.route('/api/reset-password/confirm', methods=['POST'])
@limiter.limit("3 per hour")
def api_confirm_reset_password():
    """Confirm password reset"""
    data = request.get_json()
    token = data.get('token')
    new_password = data.get('new_password')
    
    if not token or not new_password:
        return jsonify({'error': 'Token and password required'}), 400
    
    if len(new_password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    
    user = User.query.filter_by(reset_token=token).first()
    if not user:
        return jsonify({'error': 'Invalid token'}), 400
    
    if user.reset_token_expiry and user.reset_token_expiry < datetime.utcnow():
        return jsonify({'error': 'Token expired'}), 400
    
    user.password_hash = generate_password_hash(new_password)
    user.reset_token = None
    user.reset_token_expiry = None
    db.session.commit()
    
    log_audit(user.id, 'reset_password', {'success': True})
    
    # Invalidate all sessions
    sessions = Session.query.filter_by(user_id=user.id, is_active=True).all()
    for s in sessions:
        s.is_active = False
    db.session.commit()
    
    return jsonify({'message': 'Password reset successfully'}), 200

@app.route('/api/logout', methods=['POST'])
@jwt_required
def api_logout():
    """API Logout"""
    auth_header = request.headers.get('Authorization')
    token = auth_header.split(' ')[1] if auth_header else None
    
    if token:
        session = Session.query.filter_by(session_token=token, is_active=True).first()
        if session:
            session.is_active = False
            db.session.commit()
    
    log_audit(g.current_user.id, 'logout', {'ip': request.remote_addr})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/logout/all', methods=['POST'])
@jwt_required
def api_logout_all():
    """Logout from all devices"""
    sessions = Session.query.filter_by(user_id=g.current_user.id, is_active=True).all()
    for s in sessions:
        s.is_active = False
    db.session.commit()
    
    log_audit(g.current_user.id, 'logout_all', {'ip': request.remote_addr})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/profile', methods=['GET'])
@jwt_required
def api_get_profile():
    """Get user profile"""
    user = g.current_user
    return jsonify({
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'phone': user.phone,
        'location': user.location,
        'latitude': user.latitude,
        'longitude': user.longitude,
        'credits': user.credits,
        'rating': user.rating,
        'total_ratings': user.total_ratings,
        'created_at': user.created_at.isoformat() if user.created_at else None,
        'is_active': user.is_active,
        'is_verified': user.is_verified,
        'is_admin': user.is_admin,
        'referral_code': user.referral_code,
        'referral_earnings': user.referral_earnings
    }), 200

@app.route('/api/profile', methods=['PUT'])
@jwt_required
def api_update_profile():
    """Update user profile"""
    data = request.get_json()
    user = g.current_user
    
    if data.get('email'):
        if data['email'] != user.email and User.query.filter_by(email=data['email']).first():
            return jsonify({'error': 'Email already taken'}), 400
        user.email = data['email']
        user.is_verified = False
        send_verification_email(user)
    
    if data.get('phone'):
        if data['phone'] != user.phone and User.query.filter_by(phone=data['phone']).first():
            return jsonify({'error': 'Phone already taken'}), 400
        user.phone = data['phone']
    
    if data.get('location'):
        user.location = data['location']
    if data.get('latitude') is not None:
        user.latitude = data['latitude']
    if data.get('longitude') is not None:
        user.longitude = data['longitude']
    
    db.session.commit()
    log_audit(user.id, 'update_profile', {'fields': list(data.keys())})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/profile/change-password', methods=['POST'])
@jwt_required
def api_change_password():
    """Change password"""
    data = request.get_json()
    current_password = data.get('current_password')
    new_password = data.get('new_password')
    
    if not current_password or not new_password:
        return jsonify({'error': 'Current and new password required'}), 400
    
    if len(new_password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    
    user = g.current_user
    if not check_password_hash(user.password_hash, current_password):
        return jsonify({'error': 'Current password is incorrect'}), 401
    
    user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    
    log_audit(user.id, 'change_password', {'success': True})
    
    return jsonify({'message': 'Password changed successfully'}), 200

# ============================================================
# API ROUTES - NOTIFICATIONS
# ============================================================

@app.route('/api/notifications', methods=['GET'])
@jwt_required
def api_get_notifications():
    """Get user's notifications"""
    limit = request.args.get('limit', 50, type=int)
    unread_only = request.args.get('unread_only', 'false').lower() == 'true'
    
    query = Notification.query.filter_by(user_id=g.current_user.id)
    if unread_only:
        query = query.filter_by(read=False)
    
    notifications = query.order_by(Notification.created_at.desc()).limit(limit).all()
    
    result = []
    for n in notifications:
        result.append({
            'id': n.id,
            'title': n.title,
            'message': n.message,
            'type': n.type,
            'read': n.read,
            'data': n.data,
            'created_at': n.created_at.isoformat() if n.created_at else None
        })
    
    return jsonify(result), 200

@app.route('/api/notifications/<int:notification_id>/read', methods=['POST'])
@jwt_required
def api_mark_notification_read(notification_id):
    """Mark a notification as read"""
    notification = Notification.query.get_or_404(notification_id)
    
    if notification.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    notification.read = True
    db.session.commit()
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/notifications/read-all', methods=['POST'])
@jwt_required
def api_read_all_notifications():
    """Mark all notifications as read"""
    Notification.query.filter_by(
        user_id=g.current_user.id,
        read=False
    ).update({'read': True})
    db.session.commit()
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/notifications/unread-count', methods=['GET'])
@jwt_required
def api_get_unread_count():
    """Get unread notification count"""
    count = Notification.query.filter_by(
        user_id=g.current_user.id,
        read=False
    ).count()
    
    return jsonify({'count': count}), 200

# ============================================================
# API ROUTES - CREDITS
# ============================================================

@app.route('/api/credits', methods=['GET'])
@jwt_required
def api_get_credits():
    """Get user's credit balance"""
    return jsonify({'credits': g.current_user.credits}), 200

@app.route('/api/credits/transfer', methods=['POST'])
@jwt_required
@limiter.limit("5 per day")
def api_transfer_credits():
    """Transfer credits to another user"""
    data = request.get_json()
    username = data.get('username')
    amount = float(data.get('amount', 0))
    
    if not username:
        return jsonify({'error': 'Username required'}), 400
    
    if amount <= 0:
        return jsonify({'error': 'Amount must be positive'}), 400
    
    if amount > g.current_user.credits:
        return jsonify({'error': 'Insufficient credits'}), 400
    
    recipient = User.query.filter_by(username=username).first()
    if not recipient:
        return jsonify({'error': 'User not found'}), 404
    
    if recipient.id == g.current_user.id:
        return jsonify({'error': 'Cannot transfer to yourself'}), 400
    
    g.current_user.credits -= amount
    recipient.credits += amount
    
    tx_ref = secrets.token_hex(16)
    transaction = Transaction(
        user_id=g.current_user.id,
        type='debit',
        amount=amount,
        description=f'Transfer to {username}',
        reference=tx_ref
    )
    db.session.add(transaction)
    
    tx_ref2 = secrets.token_hex(16)
    transaction2 = Transaction(
        user_id=recipient.id,
        type='credit',
        amount=amount,
        description=f'Transfer from {g.current_user.username}',
        reference=tx_ref2
    )
    db.session.add(transaction2)
    
    db.session.commit()
    
    notify_user(recipient.id, "Credits received",
               f"{g.current_user.username} sent you {amount:.2f} GB",
               "credit")
    
    log_audit(g.current_user.id, 'transfer_credits', {
        'amount': amount,
        'recipient': recipient.id
    })
    
    return jsonify({
        'message': f'Sent {amount:.2f} GB to {username}',
        'new_balance': g.current_user.credits
    }), 200

# ============================================================
# API ROUTES - POSTS
# ============================================================

@app.route('/api/posts', methods=['GET'])
@jwt_required
def api_get_posts():
    """Get all active posts"""
    post_type = request.args.get('type')
    limit = request.args.get('limit', 50, type=int)
    offset = request.args.get('offset', 0, type=int)
    
    query = Post.query.filter(Post.status == 'active')
    if post_type:
        query = query.filter(Post.post_type == post_type)
    
    query = query.order_by(Post.is_boosted.desc(), Post.created_at.desc())
    posts = query.limit(limit).offset(offset).all()
    
    result = []
    for post in posts:
        user = User.query.get(post.user_id)
        post.views += 1
        
        result.append({
            'id': post.id,
            'user_id': post.user_id,
            'username': user.username if user else 'unknown',
            'post_type': post.post_type,
            'price_per_gb': post.price_per_gb,
            'bandwidth_mbps': post.bandwidth_mbps,
            'location': post.location,
            'description': post.description,
            'status': post.status,
            'created_at': post.created_at.isoformat() if post.created_at else None,
            'expires_at': post.expires_at.isoformat() if post.expires_at else None,
            'user_rating': user.rating if user else 0,
            'views': post.views,
            'shares': post.shares,
            'is_boosted': post.is_boosted
        })
    
    db.session.commit()
    return jsonify(result), 200

@app.route('/api/posts/my', methods=['GET'])
@jwt_required
def api_get_my_posts():
    """Get current user's posts"""
    posts = Post.query.filter_by(user_id=g.current_user.id).order_by(Post.created_at.desc()).all()
    
    result = []
    for post in posts:
        result.append({
            'id': post.id,
            'post_type': post.post_type,
            'price_per_gb': post.price_per_gb,
            'bandwidth_mbps': post.bandwidth_mbps,
            'location': post.location,
            'description': post.description,
            'status': post.status,
            'created_at': post.created_at.isoformat() if post.created_at else None,
            'expires_at': post.expires_at.isoformat() if post.expires_at else None,
            'views': post.views,
            'shares': post.shares,
            'is_boosted': post.is_boosted
        })
    
    return jsonify(result), 200

@app.route('/api/posts', methods=['POST'])
@jwt_required
@limiter.limit("10 per day")
def api_create_post():
    """Create a new post"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing data'}), 400
    
    post_type = data.get('post_type', 'free')
    price_per_gb = float(data.get('price_per_gb', 0))
    bandwidth_mbps = int(data.get('bandwidth_mbps', 10))
    location = data.get('location', g.current_user.location or '')
    description = data.get('description', '')
    is_boosted = data.get('is_boosted', False)
    
    if is_boosted and g.current_user.credits < Config.POST_BOOST_COST:
        return jsonify({'error': f'Insufficient credits for boost ({Config.POST_BOOST_COST} GB required)'}), 400
    
    post = Post(
        user_id=g.current_user.id,
        post_type=post_type,
        price_per_gb=price_per_gb,
        bandwidth_mbps=bandwidth_mbps,
        location=location,
        description=description,
        is_boosted=is_boosted,
        boost_expires_at=datetime.utcnow() + timedelta(days=1) if is_boosted else None
    )
    db.session.add(post)
    db.session.commit()
    
    if is_boosted:
        g.current_user.credits -= Config.POST_BOOST_COST
        db.session.commit()
    
    # Notify friends
    friendships = Friendship.query.filter(
        or_(Friendship.user_id == g.current_user.id, Friendship.friend_id == g.current_user.id),
        Friendship.status == 'accepted'
    ).all()
    
    for f in friendships:
        friend_id = f.friend_id if f.user_id == g.current_user.id else f.user_id
        notify_user(friend_id, "New post from friend!",
                   f"{g.current_user.username} is sharing {bandwidth_mbps} Mbps in {location}",
                   "marketplace")
    
    log_audit(g.current_user.id, 'create_post', {'post_id': post.id})
    
    return jsonify({
        'id': post.id,
        'message': 'Post created successfully'
    }), 201

@app.route('/api/posts/<int:post_id>', methods=['PUT'])
@jwt_required
def api_update_post(post_id):
    """Update a post"""
    post = Post.query.get_or_404(post_id)
    
    if post.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    data = request.get_json()
    if data.get('price_per_gb') is not None:
        post.price_per_gb = float(data['price_per_gb'])
    if data.get('bandwidth_mbps') is not None:
        post.bandwidth_mbps = int(data['bandwidth_mbps'])
    if data.get('location'):
        post.location = data['location']
    if data.get('description'):
        post.description = data['description']
    if data.get('status'):
        post.status = data['status']
    
    db.session.commit()
    log_audit(g.current_user.id, 'update_post', {'post_id': post.id})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/posts/<int:post_id>', methods=['DELETE'])
@jwt_required
def api_delete_post(post_id):
    """Delete a post"""
    post = Post.query.get_or_404(post_id)
    
    if post.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    post.status = 'deleted'
    db.session.commit()
    log_audit(g.current_user.id, 'delete_post', {'post_id': post_id})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/posts/<int:post_id>/boost', methods=['POST'])
@jwt_required
def api_boost_post(post_id):
    """Boost a post"""
    post = Post.query.get_or_404(post_id)
    
    if post.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    if g.current_user.credits < Config.POST_BOOST_COST:
        return jsonify({'error': f'Insufficient credits ({Config.POST_BOOST_COST} GB required)'}), 400
    
    post.is_boosted = True
    post.boost_expires_at = datetime.utcnow() + timedelta(days=1)
    g.current_user.credits -= Config.POST_BOOST_COST
    db.session.commit()
    
    log_audit(g.current_user.id, 'boost_post', {'post_id': post_id})
    
    return jsonify({'message': 'Post boosted successfully'}), 200

# ============================================================
# API ROUTES - CONNECTIONS
# ============================================================

@app.route('/api/connections', methods=['GET'])
@jwt_required
def api_get_connections():
    """Get user's connections"""
    limit = request.args.get('limit', 50, type=int)
    status = request.args.get('status')
    
    query = Connection.query.filter(
        or_(Connection.buyer_id == g.current_user.id, Connection.provider_id == g.current_user.id)
    )
    
    if status:
        query = query.filter(Connection.status == status)
    
    connections = query.order_by(Connection.started_at.desc()).limit(limit).all()
    
    result = []
    for conn in connections:
        buyer = User.query.get(conn.buyer_id)
        provider = User.query.get(conn.provider_id)
        post = Post.query.get(conn.post_id)
        
        result.append({
            'id': conn.id,
            'post_id': conn.post_id,
            'buyer_id': conn.buyer_id,
            'provider_id': conn.provider_id,
            'buyer_username': buyer.username if buyer else 'unknown',
            'provider_username': provider.username if provider else 'unknown',
            'status': conn.status,
            'cost': conn.cost,
            'usage_sent': conn.usage_sent,
            'usage_received': conn.usage_received,
            'rating': conn.rating,
            'review': conn.review,
            'bandwidth_used': conn.bandwidth_used,
            'qos_level': conn.qos_level,
            'started_at': conn.started_at.isoformat() if conn.started_at else None,
            'ended_at': conn.ended_at.isoformat() if conn.ended_at else None,
            'post': {
                'post_type': post.post_type if post else None,
                'price_per_gb': post.price_per_gb if post else 0,
                'bandwidth_mbps': post.bandwidth_mbps if post else 0,
                'location': post.location if post else None
            }
        })
    
    return jsonify(result), 200

@app.route('/api/connections/<int:post_id>', methods=['POST'])
@jwt_required
@limiter.limit("10 per day")
def api_request_connection(post_id):
    """Request a connection to a post"""
    post = Post.query.get_or_404(post_id)
    
    if post.user_id == g.current_user.id:
        return jsonify({'error': 'Cannot connect to your own post'}), 400
    if post.status != 'active':
        return jsonify({'error': 'Post is not active'}), 400
    
    existing = Connection.query.filter_by(
        post_id=post_id,
        buyer_id=g.current_user.id
    ).filter(Connection.status.in_(['pending', 'active'])).first()
    
    if existing:
        return jsonify({'error': 'Already connected or pending request'}), 400
    
    data = request.get_json() or {}
    conn = Connection(
        post_id=post_id,
        buyer_id=g.current_user.id,
        provider_id=post.user_id,
        status='pending',
        qos_level=data.get('qos_level', 1)
    )
    db.session.add(conn)
    db.session.commit()
    
    notify_user(post.user_id, "New connection request!",
               f"{g.current_user.username} wants to connect to your internet",
               "connection")
    
    log_audit(g.current_user.id, 'request_connection', {'post_id': post_id})
    
    return jsonify({
        'id': conn.id,
        'status': 'pending',
        'message': 'Connection request sent'
    }), 201

@app.route('/api/connections/<int:connection_id>/accept', methods=['POST'])
@jwt_required
def api_accept_connection(connection_id):
    """Accept a connection request"""
    conn = Connection.query.get_or_404(connection_id)
    
    if conn.provider_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    if conn.status != 'pending':
        return jsonify({'error': f'Connection is already {conn.status}'}), 400
    
    conn.status = 'active'
    conn.started_at = datetime.utcnow()
    db.session.commit()
    
    notify_user(conn.buyer_id, "Connection accepted!",
               f"{g.current_user.username} has accepted your connection request",
               "connection")
    
    log_audit(g.current_user.id, 'accept_connection', {'connection_id': connection_id})
    
    return jsonify({'status': 'accepted'}), 200

@app.route('/api/connections/<int:connection_id>/reject', methods=['POST'])
@jwt_required
def api_reject_connection(connection_id):
    """Reject a connection request"""
    conn = Connection.query.get_or_404(connection_id)
    
    if conn.provider_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    if conn.status != 'pending':
        return jsonify({'error': f'Connection is already {conn.status}'}), 400
    
    conn.status = 'rejected'
    db.session.commit()
    
    notify_user(conn.buyer_id, "Connection rejected",
               f"{g.current_user.username} rejected your connection request",
               "connection")
    
    return jsonify({'status': 'rejected'}), 200

@app.route('/api/connections/<int:connection_id>/complete', methods=['POST'])
@jwt_required
def api_complete_connection(connection_id):
    """Complete a connection"""
    conn = Connection.query.get_or_404(connection_id)
    
    if conn.buyer_id != g.current_user.id and conn.provider_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    if conn.status != 'active':
        return jsonify({'error': f'Connection is {conn.status}, not active'}), 400
    
    conn.status = 'completed'
    conn.ended_at = datetime.utcnow()
    
    # Calculate cost if paid
    post = Post.query.get(conn.post_id)
    if post and post.post_type == 'sell' and conn.cost > 0:
        buyer = User.query.get(conn.buyer_id)
        provider = User.query.get(conn.provider_id)
        if buyer and provider and buyer.credits >= conn.cost:
            buyer.credits -= conn.cost
            provider.credits += conn.cost
            
            provider_node = Node.query.filter_by(user_id=conn.provider_id).first()
            if provider_node:
                total_bytes = conn.usage_sent + conn.usage_received
                provider_node.total_shared_gb += total_bytes / (1024**3)
                provider_node.total_earned += conn.cost
            db.session.commit()
    
    db.session.commit()
    log_audit(g.current_user.id, 'complete_connection', {'connection_id': connection_id})
    
    return jsonify({'status': 'completed'}), 200

@app.route('/api/connections/<int:connection_id>/rate', methods=['POST'])
@jwt_required
def api_rate_connection(connection_id):
    """Rate a connection"""
    conn = Connection.query.get_or_404(connection_id)
    
    if conn.buyer_id != g.current_user.id and conn.provider_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    if conn.status != 'completed':
        return jsonify({'error': 'Can only rate completed connections'}), 400
    
    data = request.get_json()
    rating = data.get('rating')
    review = data.get('review', '')
    
    if not rating or not 1 <= rating <= 5:
        return jsonify({'error': 'Rating must be between 1 and 5'}), 400
    
    conn.rating = rating
    conn.review = review
    db.session.commit()
    
    # Update user rating
    user = User.query.get(conn.provider_id if conn.buyer_id == g.current_user.id else conn.buyer_id)
    if user:
        total = user.total_ratings * user.rating + rating
        user.total_ratings += 1
        user.rating = total / user.total_ratings
        db.session.commit()
    
    log_audit(g.current_user.id, 'rate_connection', {'connection_id': connection_id})
    
    return jsonify({'status': 'rated'}), 200

# ============================================================
# API ROUTES - USAGE
# ============================================================

@app.route('/api/usage/history', methods=['GET'])
@jwt_required
def api_get_usage_history():
    """Get user's usage history"""
    limit = request.args.get('limit', 100, type=int)
    offset = request.args.get('offset', 0, type=int)
    
    usage = Usage.query.filter(
        or_(Usage.from_user_id == g.current_user.id, Usage.to_user_id == g.current_user.id)
    ).order_by(Usage.start_time.desc()).limit(limit).offset(offset).all()
    
    result = []
    for u in usage:
        from_user = User.query.get(u.from_user_id)
        to_user = User.query.get(u.to_user_id)
        
        direction = 'sent' if u.from_user_id == g.current_user.id else 'received'
        peer = to_user.username if direction == 'sent' else from_user.username
        
        duration = 0
        if u.end_time:
            duration = (u.end_time - u.start_time).total_seconds()
        
        result.append({
            'id': u.id,
            'from_user_id': u.from_user_id,
            'to_user_id': u.to_user_id,
            'peer': peer,
            'direction': direction,
            'bytes_sent': u.bytes_sent,
            'bytes_received': u.bytes_received,
            'cost': u.cost,
            'status': u.status,
            'start_time': u.start_time.isoformat() if u.start_time else None,
            'end_time': u.end_time.isoformat() if u.end_time else None,
            'duration': duration
        })
    
    return jsonify(result), 200

@app.route('/api/usage/stats', methods=['GET'])
@jwt_required
def api_get_usage_stats():
    """Get usage statistics"""
    user_id = g.current_user.id
    
    # Time periods
    today = datetime.utcnow().date()
    today_start = datetime(today.year, today.month, today.day)
    week_start = today - timedelta(days=today.weekday())
    week_start = datetime(week_start.year, week_start.month, week_start.day)
    month_start = datetime(today.year, today.month, 1)
    
    # All usage
    total_usage = Usage.query.filter(
        or_(Usage.from_user_id == user_id, Usage.to_user_id == user_id),
        Usage.status == 'completed'
    ).all()
    
    today_usage = Usage.query.filter(
        or_(Usage.from_user_id == user_id, Usage.to_user_id == user_id),
        Usage.start_time >= today_start,
        Usage.status == 'completed'
    ).all()
    
    week_usage = Usage.query.filter(
        or_(Usage.from_user_id == user_id, Usage.to_user_id == user_id),
        Usage.start_time >= week_start,
        Usage.status == 'completed'
    ).all()
    
    month_usage = Usage.query.filter(
        or_(Usage.from_user_id == user_id, Usage.to_user_id == user_id),
        Usage.start_time >= month_start,
        Usage.status == 'completed'
    ).all()
    
    def calc_usage(usage_list):
        sent = sum(u.bytes_sent for u in usage_list)
        received = sum(u.bytes_received for u in usage_list)
        cost = sum(u.cost for u in usage_list)
        return sent, received, cost
    
    total_sent, total_recv, total_cost = calc_usage(total_usage)
    today_sent, today_recv, today_cost = calc_usage(today_usage)
    week_sent, week_recv, week_cost = calc_usage(week_usage)
    month_sent, month_recv, month_cost = calc_usage(month_usage)
    
    return jsonify({
        'total': {
            'sent_gb': round(total_sent / (1024**3), 2),
            'received_gb': round(total_recv / (1024**3), 2),
            'cost': round(total_cost, 2)
        },
        'today': {
            'sent_gb': round(today_sent / (1024**3), 2),
            'received_gb': round(today_recv / (1024**3), 2),
            'cost': round(today_cost, 2)
        },
        'week': {
            'sent_gb': round(week_sent / (1024**3), 2),
            'received_gb': round(week_recv / (1024**3), 2),
            'cost': round(week_cost, 2)
        },
        'month': {
            'sent_gb': round(month_sent / (1024**3), 2),
            'received_gb': round(month_recv / (1024**3), 2),
            'cost': round(month_cost, 2)
        }
    }), 200

# ============================================================
# API ROUTES - PAYMENTS
# ============================================================

@app.route('/api/payments/momo/initiate', methods=['POST'])
@jwt_required
@limiter.limit(Config.RATE_LIMIT_PAYMENT)
def api_initiate_momo_payment():
    """Initiate MTN MoMo payment"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing data'}), 400
    
    phone = data.get('phone')
    amount = float(data.get('amount', 0))
    discount_code = data.get('discount_code', '')
    
    if not phone:
        return jsonify({'error': 'Phone number required'}), 400
    if amount < 100:
        return jsonify({'error': 'Minimum amount is 100 RWF'}), 400
    
    # Apply discount
    discount_amount = 0
    if discount_code:
        promotion = Promotion.query.filter_by(code=discount_code).first()
        if promotion and promotion.expires_at > datetime.utcnow():
            if promotion.max_uses == 0 or promotion.used_count < promotion.max_uses:
                if promotion.discount_percent:
                    discount_amount = amount * (promotion.discount_percent / 100)
                elif promotion.discount_amount:
                    discount_amount = min(promotion.discount_amount, amount)
                promotion.used_count += 1
                db.session.commit()
    
    final_amount = amount - discount_amount
    
    phone = phone.replace(' ', '').replace('-', '')
    if phone.startswith('0'):
        phone = '250' + phone[1:]
    elif not phone.startswith('250'):
        phone = '250' + phone
    
    credits = final_amount / Config.CREDITS_PER_RWF
    tx_ref = f"mesh-{g.current_user.id}-{secrets.token_hex(8)}"
    
    purchase = CreditPurchase(
        user_id=g.current_user.id,
        amount=final_amount,
        currency='RWF',
        credits_added=credits,
        transaction_ref=tx_ref,
        phone=phone,
        status='pending',
        discount_code=discount_code,
        discount_amount=discount_amount
    )
    db.session.add(purchase)
    db.session.commit()
    
    success, message = initiate_momo_payment(phone, final_amount, tx_ref)
    
    if success:
        log_audit(g.current_user.id, 'initiate_payment', {'amount': final_amount})
        return jsonify({
            'status': 'pending',
            'transaction_ref': tx_ref,
            'message': 'Payment request sent',
            'credits_added': credits,
            'discount_applied': discount_amount
        }), 200
    else:
        purchase.status = 'failed'
        db.session.commit()
        return jsonify({'error': message}), 400

@app.route('/api/payments/status/<tx_ref>', methods=['GET'])
@jwt_required
def api_get_payment_status(tx_ref):
    """Get payment status"""
    purchase = CreditPurchase.query.filter_by(transaction_ref=tx_ref).first()
    
    if not purchase:
        return jsonify({'error': 'Transaction not found'}), 404
    if purchase.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    return jsonify({
        'status': purchase.status,
        'amount': purchase.amount,
        'credits_added': purchase.credits_added,
        'transaction_ref': purchase.transaction_ref,
        'phone': purchase.phone,
        'payment_method': purchase.payment_method,
        'discount_code': purchase.discount_code,
        'discount_amount': purchase.discount_amount,
        'created_at': purchase.created_at.isoformat() if purchase.created_at else None,
        'completed_at': purchase.completed_at.isoformat() if purchase.completed_at else None
    }), 200

@app.route('/api/payments/history', methods=['GET'])
@jwt_required
def api_get_payment_history():
    """Get payment history"""
    limit = request.args.get('limit', 50, type=int)
    
    purchases = CreditPurchase.query.filter_by(
        user_id=g.current_user.id
    ).order_by(CreditPurchase.created_at.desc()).limit(limit).all()
    
    result = []
    for p in purchases:
        result.append({
            'id': p.id,
            'amount': p.amount,
            'currency': p.currency,
            'credits_added': p.credits_added,
            'status': p.status,
            'transaction_ref': p.transaction_ref,
            'phone': p.phone,
            'payment_method': p.payment_method,
            'discount_code': p.discount_code,
            'discount_amount': p.discount_amount,
            'created_at': p.created_at.isoformat() if p.created_at else None,
            'completed_at': p.completed_at.isoformat() if p.completed_at else None
        })
    
    return jsonify(result), 200

# ============================================================
# API ROUTES - FRIENDS
# ============================================================

@app.route('/api/friends', methods=['GET'])
@jwt_required
def api_get_friends():
    """Get user's friends"""
    friendships = Friendship.query.filter(
        or_(Friendship.user_id == g.current_user.id, Friendship.friend_id == g.current_user.id),
        Friendship.status == 'accepted'
    ).all()
    
    result = []
    for f in friendships:
        friend_id = f.friend_id if f.user_id == g.current_user.id else f.user_id
        friend = User.query.get(friend_id)
        if friend:
            node = Node.query.filter_by(user_id=friend_id).first()
            result.append({
                'id': friend.id,
                'username': friend.username,
                'location': friend.location,
                'rating': friend.rating,
                'is_online': node.is_online if node else False,
                'node_id': node.id if node else None,
                'friendship_id': f.id
            })
    
    return jsonify(result), 200

@app.route('/api/friends/pending', methods=['GET'])
@jwt_required
def api_get_pending_friends():
    """Get pending friend requests"""
    friendships = Friendship.query.filter_by(
        friend_id=g.current_user.id,
        status='pending'
    ).all()
    
    result = []
    for f in friendships:
        user = User.query.get(f.user_id)
        if user:
            result.append({
                'id': f.id,
                'user_id': user.id,
                'username': user.username,
                'location': user.location,
                'rating': user.rating,
                'created_at': f.created_at.isoformat() if f.created_at else None
            })
    
    return jsonify(result), 200

@app.route('/api/friends/add', methods=['POST'])
@jwt_required
@limiter.limit("10 per day")
def api_add_friend():
    """Add a friend"""
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Missing data'}), 400
    
    username = data.get('username')
    if not username:
        return jsonify({'error': 'Username required'}), 400
    
    friend = User.query.filter_by(username=username).first()
    if not friend:
        return jsonify({'error': 'User not found'}), 404
    if friend.id == g.current_user.id:
        return jsonify({'error': 'Cannot add yourself'}), 400
    
    existing = Friendship.query.filter(
        or_(
            and_(Friendship.user_id == g.current_user.id, Friendship.friend_id == friend.id),
            and_(Friendship.user_id == friend.id, Friendship.friend_id == g.current_user.id)
        )
    ).first()
    
    if existing:
        return jsonify({'error': 'Already friends or pending'}), 400
    
    friendship = Friendship(
        user_id=g.current_user.id,
        friend_id=friend.id,
        status='pending'
    )
    db.session.add(friendship)
    db.session.commit()
    
    notify_user(friend.id, "Friend request",
               f"{g.current_user.username} wants to be friends",
               "friend")
    
    log_audit(g.current_user.id, 'add_friend', {'friend_id': friend.id})
    
    return jsonify({
        'id': friendship.id,
        'message': 'Friend request sent'
    }), 201

@app.route('/api/friends/<int:friendship_id>/accept', methods=['POST'])
@jwt_required
def api_accept_friend(friendship_id):
    """Accept a friend request"""
    friendship = Friendship.query.get_or_404(friendship_id)
    
    if friendship.friend_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    if friendship.status != 'pending':
        return jsonify({'error': 'Request already handled'}), 400
    
    friendship.status = 'accepted'
    friendship.updated_at = datetime.utcnow()
    db.session.commit()
    
    notify_user(friendship.user_id, "Friend request accepted",
               f"{g.current_user.username} accepted your friend request",
               "friend")
    
    log_audit(g.current_user.id, 'accept_friend', {'friendship_id': friendship_id})
    
    return jsonify({'status': 'accepted'}), 200

@app.route('/api/friends/<int:friendship_id>/reject', methods=['POST'])
@jwt_required
def api_reject_friend(friendship_id):
    """Reject a friend request"""
    friendship = Friendship.query.get_or_404(friendship_id)
    
    if friendship.friend_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    db.session.delete(friendship)
    db.session.commit()
    
    log_audit(g.current_user.id, 'reject_friend', {'friendship_id': friendship_id})
    
    return jsonify({'status': 'rejected'}), 200

# ============================================================
# API ROUTES - NODES
# ============================================================

@app.route('/api/nodes/register', methods=['POST'])
def register_node():
    """Register a node"""
    data = request.get_json()
    if not data or 'id' not in data:
        return jsonify({'error': 'missing id'}), 400
    
    username = data.get('user_id', 'anon')
    user = User.query.filter_by(username=username).first()
    if not user:
        user = User(username=username, password_hash='')
        db.session.add(user)
        db.session.commit()
    
    node = Node.query.get(data['id'])
    if node:
        node.ip = data.get('ip', node.ip)
        node.wg_pub_key = data.get('wg_pub_key', node.wg_pub_key)
        node.listen_port = data.get('listen_port', node.listen_port)
        node.bandwidth_mbps = data.get('bandwidth_mbps', node.bandwidth_mbps)
        node.country = data.get('country', node.country)
        node.city = data.get('city', node.city)
        node.latitude = data.get('latitude', node.latitude)
        node.longitude = data.get('longitude', node.longitude)
        node.is_paid = data.get('is_paid', node.is_paid)
        node.price_per_gb = data.get('price_per_gb', node.price_per_gb)
        node.daily_quota_gb = data.get('daily_quota_gb', node.daily_quota_gb)
        node.monthly_quota_gb = data.get('monthly_quota_gb', node.monthly_quota_gb)
        node.last_seen = datetime.utcnow()
        node.is_online = True
    else:
        node = Node(
            id=data['id'],
            user_id=user.id,
            ip=data.get('ip', ''),
            wg_pub_key=data.get('wg_pub_key', ''),
            listen_port=data.get('listen_port', 51820),
            bandwidth_mbps=data.get('bandwidth_mbps', 10),
            country=data.get('country', 'US'),
            city=data.get('city', ''),
            latitude=data.get('latitude'),
            longitude=data.get('longitude'),
            is_paid=data.get('is_paid', False),
            price_per_gb=data.get('price_per_gb', 0.0),
            daily_quota_gb=data.get('daily_quota_gb', 0.0),
            monthly_quota_gb=data.get('monthly_quota_gb', 0.0),
            last_seen=datetime.utcnow(),
            is_online=True
        )
        db.session.add(node)
    
    db.session.commit()
    return jsonify({'status': 'ok', 'id': data['id']})

@app.route('/api/nodes/heartbeat', methods=['POST'])
def heartbeat():
    """Node heartbeat"""
    data = request.get_json()
    if not data or 'node_id' not in data:
        return jsonify({'error': 'missing node_id'}), 400
    
    node = Node.query.get(data['node_id'])
    if not node:
        return jsonify({'error': 'node not found'}), 404
    
    node.last_seen = datetime.utcnow()
    node.is_online = True
    if data.get('uptime'):
        node.uptime_seconds = data.get('uptime')
    
    db.session.commit()
    return jsonify({'status': 'ok'})

@app.route('/api/nodes/nearby', methods=['GET'])
def get_nearby_nodes():
    """Get nearby nodes"""
    node_id = request.args.get('node_id')
    latitude = request.args.get('latitude', type=float)
    longitude = request.args.get('longitude', type=float)
    radius_km = request.args.get('radius', type=float, default=50)
    
    timeout = 120
    cutoff = datetime.utcnow() - timedelta(seconds=timeout)
    
    query = Node.query.filter(Node.id != node_id, Node.last_seen > cutoff, Node.is_online == True)
    
    if latitude and longitude:
        lat_range = radius_km / 111.32
        lon_range = radius_km / (111.32 * abs(latitude) / 180)
        query = query.filter(
            Node.latitude.between(latitude - lat_range, latitude + lat_range),
            Node.longitude.between(longitude - lon_range, longitude + lon_range)
        )
    
    nodes = query.all()
    
    result = []
    for n in nodes:
        user = User.query.get(n.user_id)
        result.append({
            'id': n.id,
            'user_id': n.user_id,
            'username': user.username if user else 'unknown',
            'ip': n.ip,
            'wg_pub_key': n.wg_pub_key,
            'listen_port': n.listen_port,
            'bandwidth_mbps': n.bandwidth_mbps,
            'country': n.country,
            'city': n.city,
            'latitude': n.latitude,
            'longitude': n.longitude,
            'is_paid': n.is_paid,
            'price_per_gb': n.price_per_gb,
            'rating': user.rating if user else 0,
            'last_seen': n.last_seen.timestamp(),
            'is_online': n.is_online,
            'total_shared_gb': n.total_shared_gb
        })
    return jsonify(result)

@app.route('/api/nodes', methods=['GET'])
def get_all_nodes():
    """Get all online nodes"""
    timeout = 120
    cutoff = datetime.utcnow() - timedelta(seconds=timeout)
    nodes = Node.query.filter(Node.last_seen > cutoff, Node.is_online == True).all()
    
    result = []
    for n in nodes:
        user = User.query.get(n.user_id)
        result.append({
            'id': n.id,
            'user_id': n.user_id,
            'username': user.username if user else 'unknown',
            'ip': n.ip,
            'wg_pub_key': n.wg_pub_key,
            'listen_port': n.listen_port,
            'bandwidth_mbps': n.bandwidth_mbps,
            'country': n.country,
            'city': n.city,
            'latitude': n.latitude,
            'longitude': n.longitude,
            'is_paid': n.is_paid,
            'price_per_gb': n.price_per_gb,
            'rating': user.rating if user else 0,
            'last_seen': n.last_seen.timestamp(),
            'is_online': n.is_online
        })
    return jsonify(result)

@app.route('/api/nodes/<node_id>', methods=['GET'])
@jwt_required
def api_get_node(node_id):
    """Get node details"""
    node = Node.query.get(node_id)
    if not node:
        return jsonify({'error': 'Node not found'}), 404
    
    user = User.query.get(node.user_id)
    
    return jsonify({
        'id': node.id,
        'user_id': node.user_id,
        'username': user.username if user else 'unknown',
        'ip': node.ip,
        'wg_pub_key': node.wg_pub_key,
        'listen_port': node.listen_port,
        'bandwidth_mbps': node.bandwidth_mbps,
        'country': node.country,
        'city': node.city,
        'latitude': node.latitude,
        'longitude': node.longitude,
        'is_paid': node.is_paid,
        'price_per_gb': node.price_per_gb,
        'is_online': node.is_online,
        'last_seen': node.last_seen.timestamp() if node.last_seen else None,
        'uptime_seconds': node.uptime_seconds,
        'total_shared_gb': node.total_shared_gb,
        'total_earned': node.total_earned,
        'rating': user.rating if user else 0
    }), 200

@app.route('/api/nodes/offline', methods=['POST'])
@jwt_required
def api_node_offline():
    """Mark node as offline"""
    data = request.get_json()
    if not data or 'node_id' not in data:
        return jsonify({'error': 'Missing node_id'}), 400
    
    node = Node.query.get(data['node_id'])
    if not node:
        return jsonify({'error': 'Node not found'}), 404
    if node.user_id != g.current_user.id:
        return jsonify({'error': 'Not authorized'}), 403
    
    node.is_online = False
    db.session.commit()
    
    return jsonify({'status': 'ok'}), 200

# ============================================================
# API ROUTES - USAGE REPORTING
# ============================================================

@app.route('/api/usage/report', methods=['POST'])
def report_usage():
    """Report usage"""
    data = request.get_json()
    if not data or 'from_node' not in data or 'to_node' not in data:
        return jsonify({'error': 'missing fields'}), 400
    
    from_node = Node.query.get(data['from_node'])
    to_node = Node.query.get(data['to_node'])
    if not from_node or not to_node:
        return jsonify({'error': 'invalid nodes'}), 400
    
    # Check daily quota
    today = datetime.utcnow().date()
    daily_used = Usage.query.filter(
        Usage.from_user_id == from_node.user_id,
        func.date(Usage.start_time) == today,
        Usage.status == 'active'
    ).with_entities(func.sum(Usage.bytes_sent + Usage.bytes_received)).scalar() or 0
    
    if from_node.daily_quota_gb > 0 and (daily_used / (1024**3)) >= from_node.daily_quota_gb:
        return jsonify({'error': 'Daily quota exceeded'}), 429
    
    usage = Usage(
        from_user_id=from_node.user_id,
        to_user_id=to_node.user_id,
        bytes_sent=data.get('bytes_sent', 0),
        bytes_received=data.get('bytes_received', 0),
        start_time=datetime.utcnow(),
        status='active'
    )
    db.session.add(usage)
    db.session.commit()
    
    return jsonify({'status': 'ok', 'usage_id': usage.id})

@app.route('/api/usage/complete', methods=['POST'])
def complete_usage():
    """Complete usage"""
    data = request.get_json()
    usage = Usage.query.get(data.get('usage_id'))
    if not usage:
        return jsonify({'error': 'not found'}), 404
    
    if usage.status == 'completed':
        return jsonify({'status': 'already completed'})
    
    usage.end_time = datetime.utcnow()
    usage.status = 'completed'
    
    from_user = User.query.get(usage.from_user_id)
    to_user = User.query.get(usage.to_user_id)
    
    from_node = Node.query.filter_by(user_id=usage.from_user_id).first()
    if from_node and from_node.is_paid and from_user and to_user:
        total_bytes = usage.bytes_sent + usage.bytes_received
        gb = total_bytes / (1024**3)
        cost = gb * from_node.price_per_gb
        usage.cost = cost
        
        if to_user.credits >= cost:
            to_user.credits -= cost
            from_user.credits += cost
            from_node.total_shared_gb += gb
            from_node.total_earned += cost
            db.session.commit()
            return jsonify({'status': 'ok', 'cost': cost})
    
    db.session.commit()
    return jsonify({'status': 'ok'})

@app.route('/api/pending-connection', methods=['GET'])
@jwt_required
def get_pending_connection():
    """Get pending connection"""
    conn = Connection.query.filter_by(buyer_id=g.current_user.id, status='pending').first()
    if not conn:
        return jsonify({'status': 'none'})
    
    provider_node = Node.query.filter_by(user_id=conn.provider_id).first()
    if not provider_node:
        conn.status = 'failed'
        db.session.commit()
        return jsonify({'status': 'none'})
    
    provider = User.query.get(conn.provider_id)
    
    return jsonify({
        'status': 'pending',
        'connection_id': conn.id,
        'provider_node_id': provider_node.id,
        'provider_ip': provider_node.ip,
        'provider_pub_key': provider_node.wg_pub_key,
        'provider_port': provider_node.listen_port,
        'provider_username': provider.username if provider else 'unknown',
        'is_paid': provider_node.is_paid,
        'price_per_gb': provider_node.price_per_gb
    })

@app.route('/api/connection-active', methods=['POST'])
@jwt_required
def connection_active():
    """Report connection active"""
    data = request.get_json()
    conn = Connection.query.get(data.get('connection_id'))
    if not conn:
        return jsonify({'error': 'not found'}), 404
    if conn.buyer_id != g.current_user.id:
        return jsonify({'error': 'not authorized'}), 403
    
    conn.status = 'active'
    conn.started_at = datetime.utcnow()
    db.session.commit()
    
    return jsonify({'status': 'ok'})

@app.route('/api/connection-status/<int:connection_id>', methods=['GET'])
@jwt_required
def connection_status(connection_id):
    """Get connection status"""
    conn = Connection.query.get_or_404(connection_id)
    if conn.buyer_id != g.current_user.id and conn.provider_id != g.current_user.id:
        return jsonify({'error': 'not authorized'}), 403
    
    return jsonify({
        'status': conn.status,
        'started_at': conn.started_at.isoformat() if conn.started_at else None,
        'usage_sent': conn.usage_sent,
        'usage_received': conn.usage_received,
        'cost': conn.cost
    })

# ============================================================
# ADMIN ROUTES
# ============================================================

@app.route('/api/admin/users', methods=['GET'])
@jwt_required
@admin_required
def admin_get_users():
    """Get all users (admin only)"""
    limit = request.args.get('limit', 100, type=int)
    offset = request.args.get('offset', 0, type=int)
    
    users = User.query.offset(offset).limit(limit).all()
    
    result = []
    for user in users:
        node = Node.query.filter_by(user_id=user.id).first()
        result.append({
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'phone': user.phone,
            'location': user.location,
            'credits': user.credits,
            'rating': user.rating,
            'is_active': user.is_active,
            'is_verified': user.is_verified,
            'is_admin': user.is_admin,
            'created_at': user.created_at.isoformat() if user.created_at else None,
            'last_active': user.last_active.isoformat() if user.last_active else None,
            'is_online': node.is_online if node else False
        })
    
    total = User.query.count()
    
    return jsonify({
        'users': result,
        'total': total,
        'limit': limit,
        'offset': offset
    }), 200

@app.route('/api/admin/users/<int:user_id>', methods=['PUT'])
@jwt_required
@admin_required
def admin_update_user(user_id):
    """Update user (admin only)"""
    user = User.query.get_or_404(user_id)
    data = request.get_json()
    
    if data.get('is_active') is not None:
        user.is_active = data['is_active']
    if data.get('is_admin') is not None:
        user.is_admin = data['is_admin']
    if data.get('credits') is not None:
        user.credits = data['credits']
    
    db.session.commit()
    log_audit(g.current_user.id, 'admin_update_user', {'user_id': user_id})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/admin/users/<int:user_id>', methods=['DELETE'])
@jwt_required
@admin_required
def admin_delete_user(user_id):
    """Delete user (admin only)"""
    user = User.query.get_or_404(user_id)
    user.is_active = False
    user.username = f"deleted_{user.id}"
    db.session.commit()
    
    log_audit(g.current_user.id, 'admin_delete_user', {'user_id': user_id})
    
    return jsonify({'status': 'ok'}), 200

@app.route('/api/admin/stats', methods=['GET'])
@jwt_required
@admin_required
def admin_get_stats():
    """Get system statistics (admin only)"""
    total_users = User.query.count()
    active_users = User.query.filter_by(is_active=True).count()
    verified_users = User.query.filter_by(is_verified=True).count()
    
    total_nodes = Node.query.count()
    online_nodes = Node.query.filter_by(is_online=True).count()
    
    total_posts = Post.query.count()
    active_posts = Post.query.filter_by(status='active').count()
    
    total_connections = Connection.query.count()
    active_connections = Connection.query.filter_by(status='active').count()
    
    total_usage = Usage.query.filter_by(status='completed').all()
    total_gb = sum((u.bytes_sent + u.bytes_received) / (1024**3) for u in total_usage)
    
    total_transactions = Transaction.query.count()
    total_amount = Transaction.query.filter_by(type='credit').with_entities(
        func.sum(Transaction.amount)).scalar() or 0
    
    return jsonify({
        'users': {
            'total': total_users,
            'active': active_users,
            'verified': verified_users
        },
        'nodes': {
            'total': total_nodes,
            'online': online_nodes
        },
        'posts': {
            'total': total_posts,
            'active': active_posts
        },
        'connections': {
            'total': total_connections,
            'active': active_connections
        },
        'usage': {
            'total_gb': round(total_gb, 2)
        },
        'transactions': {
            'total': total_transactions,
            'total_amount': round(total_amount, 2)
        }
    }), 200

# ============================================================
# CLEANUP LOOP
# ============================================================

def cleanup_loop():
    """Background cleanup tasks"""
    while True:
        time.sleep(60)
        with app.app_context():
            try:
                # Mark offline nodes
                cutoff = datetime.utcnow() - timedelta(seconds=180)
                nodes = Node.query.filter(Node.last_seen < cutoff, Node.is_online == True).all()
                for n in nodes:
                    n.is_online = False
                db.session.commit()
                
                # Expire posts
                expired_posts = Post.query.filter(
                    Post.expires_at < datetime.utcnow(),
                    Post.status == 'active'
                ).all()
                for post in expired_posts:
                    post.status = 'expired'
                db.session.commit()
                
                # Expire sessions
                expired_sessions = Session.query.filter(
                    Session.expires_at < datetime.utcnow(),
                    Session.is_active == True
                ).all()
                for s in expired_sessions:
                    s.is_active = False
                db.session.commit()
                
                # Expire blacklist entries
                expired_blacklist = Blacklist.query.filter(
                    Blacklist.expires_at < datetime.utcnow()
                ).all()
                for b in expired_blacklist:
                    db.session.delete(b)
                db.session.commit()
                
                # Expire boosts
                expired_boosts = Post.query.filter(
                    Post.boost_expires_at < datetime.utcnow(),
                    Post.is_boosted == True
                ).all()
                for post in expired_boosts:
                    post.is_boosted = False
                db.session.commit()
                
            except Exception as e:
                logger.error(f"Cleanup error: {e}")

# ============================================================
# MAIN
# ============================================================

if __name__ == '__main__':
    threading.Thread(target=cleanup_loop, daemon=True).start()
    app.run(host='0.0.0.0', port=8080, debug=True)