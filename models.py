from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
from flask_login import UserMixin

db = SQLAlchemy()

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    email = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)
    # balance in credits (1 credit = 1 GB)
    credits = db.Column(db.Float, default=0.0)

    nodes = db.relationship('Node', backref='owner', lazy=True)
    sent_usage = db.relationship('Usage', foreign_keys='Usage.from_user_id', lazy=True)
    received_usage = db.relationship('Usage', foreign_keys='Usage.to_user_id', lazy=True)

class Node(db.Model):
    id = db.Column(db.String(64), primary_key=True)  # same as node_id
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    ip = db.Column(db.String(45))
    wg_pub_key = db.Column(db.String(128))
    listen_port = db.Column(db.Integer, default=51820)
    bandwidth_mbps = db.Column(db.Integer, default=10)
    country = db.Column(db.String(2))
    city = db.Column(db.String(100))
    is_paid = db.Column(db.Boolean, default=False)
    price_per_gb = db.Column(db.Float, default=0.0)
    last_seen = db.Column(db.DateTime, default=datetime.utcnow)
    is_online = db.Column(db.Boolean, default=False)

class Usage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    from_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    to_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    bytes_sent = db.Column(db.BigInteger, default=0)
    bytes_received = db.Column(db.BigInteger, default=0)
    start_time = db.Column(db.DateTime, default=datetime.utcnow)
    end_time = db.Column(db.DateTime)
    cost = db.Column(db.Float, default=0.0)   # in credits
    status = db.Column(db.String(20), default='active')  # active, completed

class Friendship(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    friend_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    status = db.Column(db.String(20), default='pending')  # pending, accepted