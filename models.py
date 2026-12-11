from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default="user") # "admin" 或 "user"
    is_super = db.Column(db.Boolean, default=False) # 是否超级管理员
    failed_attempts = db.Column(db.Integer, default=0) # 记录连续输错次数
    is_locked = db.Column(db.Boolean, default=False)   # 是否被锁定

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        # 重设密码时，顺便重置密码错误次数和解锁
        self.failed_attempts = 0
        self.is_locked = False

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Record(db.Model):
    __tablename__ = "records"
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.String(64), nullable=False)
    agent = db.Column(db.String(64), nullable=False)
    category = db.Column(db.String(64), nullable=False)
    quantity = db.Column(db.Integer, default=0)
    price = db.Column(db.Float, default=0)
    note = db.Column(db.String(200), default="")
    month = db.Column(db.String(7), nullable=True, default=lambda: datetime.now().strftime("%Y-%m"))

    @property
    def total(self):
        return (self.quantity or 0) * (self.price or 0)

class Setting(db.Model):
    __tablename__ = "settings"
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(256), nullable=False)

    @staticmethod
    def get(key, default=None):
        item = Setting.query.get(key)
        return item.value if item else default

    @staticmethod
    def set(key, value):
        item = Setting.query.get(key)
        if item:
            item.value = value
        else:
            db.session.add(Setting(key=key, value=value))
        db.session.commit()

class Agent(db.Model):
    __tablename__ = "agents"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)

class PriceRule(db.Model):
    __tablename__ = "price_rules"
    id = db.Column(db.Integer, primary_key=True)
    agent = db.Column(db.String(64), nullable=False)
    category = db.Column(db.String(64), nullable=False)
    price = db.Column(db.Float, default=0)
    __table_args__ = (db.UniqueConstraint("agent", "category", name="uq_agent_category"),)

class FeeRecord(db.Model):
    __tablename__ = "fee_records"
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.String(64), nullable=False)
    date = db.Column(db.String(10), nullable=False)
    total_principal = db.Column(db.Float, default=0.0)
    last_month_total_principal = db.Column(db.Float, default=0.0)
    last_month_hand = db.Column(db.Float, default=0.0)
    daily_principal = db.Column(db.Float, default=0.0)
    daily_commission = db.Column(db.Float, default=0.0)
    daily_sublet = db.Column(db.Float, default=0.0)
    daily_expense = db.Column(db.Float, default=0.0)
    daily_overdue = db.Column(db.Float, default=0.0)
    daily_income = db.Column(db.Float, default=0.0)
    daily_profit = db.Column(db.Float, default=0.0)
    remark = db.Column(db.String(200), default="")

class HeaderSetting(db.Model):
    __tablename__ = "header_settings"
    key = db.Column(db.String(64), primary_key=True)
    text = db.Column(db.String(128), nullable=True) 
    color = db.Column(db.String(32), nullable=True) 
    bg_color = db.Column(db.String(32), nullable=True)

class DailyExpense(db.Model):
    __tablename__ = "daily_expenses"
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.String(64), nullable=False)
    month_str = db.Column(db.String(7), nullable=False)
    row_index = db.Column(db.Integer, nullable=False)
    date_text = db.Column(db.String(20), default="")
    note = db.Column(db.String(100), default="")
    amount = db.Column(db.Float, default=0.0)

    __table_args__ = (db.UniqueConstraint("owner", "month_str", "row_index", name="uq_owner_month_row"),)
