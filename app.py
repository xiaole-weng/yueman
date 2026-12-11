import os
import csv
import io
import re
import calendar
from functools import wraps
from datetime import datetime
from flask import (Flask, render_template, request, redirect, url_for,
                   flash, Response, jsonify)
from flask_login import (LoginManager, login_user, logout_user,
                         login_required, current_user)
from sqlalchemy import func, text
from models import db, User, Record, Setting, Agent, PriceRule, FeeRecord, HeaderSetting, DailyExpense

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
db_path = os.environ.get("DATABASE_PATH", "/data/app.db")
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

def super_admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not getattr(current_user, 'is_super', False):
            flash("需要超级管理员权限", "error")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or (current_user.role != "admin" and not getattr(current_user, 'is_super', False)):
            flash("需要管理员权限", "error")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return decorated

USERNAME_RE = re.compile(r"^[\u4e00-\u9fa5A-Za-z0-9_-]{2,32}$")
CATEGORIES = ["100-200", "250-300", "350-", "400+", "监管", "安卓500下", "安卓500上"]
DEFAULT_PRICES = {"100-200": 40, "250-300": 80, "350-": 100,
                  "400+": 120, "监管": 100, "安卓500下": 28, "安卓500上": 68}
DEFAULT_AGENTS = ["星空", "小泪", "小C", "怡丰", "小林", "小蕾", "狂妄", "小乐"]

def init_db():
    with app.app_context():
        db.create_all()
        
        # 自动检测并升级老数据库，添加 is_super, failed_attempts, is_locked
        try:
            db.session.execute(text("SELECT is_super FROM users LIMIT 1"))
        except Exception:
            db.session.rollback()
            try:
                db.session.execute(text("ALTER TABLE users ADD COLUMN is_super BOOLEAN DEFAULT 0"))
                db.session.commit()
            except Exception:
                db.session.rollback()

        try:
            db.session.execute(text("SELECT failed_attempts FROM users LIMIT 1"))
        except Exception:
            db.session.rollback()
            try:
                db.session.execute(text("ALTER TABLE users ADD COLUMN failed_attempts INTEGER DEFAULT 0"))
                db.session.commit()
            except Exception:
                db.session.rollback()

        try:
            db.session.execute(text("SELECT is_locked FROM users LIMIT 1"))
        except Exception:
            db.session.rollback()
            try:
                db.session.execute(text("ALTER TABLE users ADD COLUMN is_locked BOOLEAN DEFAULT 0"))
                db.session.commit()
            except Exception:
                db.session.rollback()

        current_m = datetime.now().strftime("%Y-%m")
        u = User.query.filter_by(username="000").first()
        if not u:
            admin = User(username="000", role="admin", is_super=True)
            admin.set_password("000")
            db.session.add(admin)
            db.session.commit()
        else:
            u.is_super = True
            u.role = "admin"
            db.session.commit()

        if Setting.get("registration_open") is None:
            Setting.set("registration_open", "0")
        if Setting.get("active_month") is None:
            Setting.set("active_month", current_m)

        for name in DEFAULT_AGENTS:
            if not Agent.query.filter_by(name=name).first():
                db.session.add(Agent(name=name))
        for agent in DEFAULT_AGENTS:
            for cat, p in DEFAULT_PRICES.items():
                if not PriceRule.query.filter_by(agent=agent, category=cat).first():
                    db.session.add(PriceRule(agent=agent, category=cat, price=p))
        db.session.commit()

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        
        if user:
            if user.is_locked:
                flash("该账号因多次密码错误已被锁定，请联系超级管理员解锁。", "error")
                return render_template("login.html", registration_open=(Setting.get("registration_open", "0") == "1"))
                
            if user.check_password(password):
                # 登录成功，重置错误次数
                user.failed_attempts = 0
                db.session.commit()
                login_user(user)
                return redirect(url_for("dashboard"))
            else:
                # 登录失败，增加错误次数
                user.failed_attempts += 1
                if user.failed_attempts >= 3:
                    user.is_locked = True
                    db.session.commit()
                    flash("您已连续输错3次密码，账号已被锁定！请联系超级管理员解锁。", "error")
                else:
                    db.session.commit()
                    flash(f"账号或密码错误，您还有 {3 - user.failed_attempts} 次机会。", "error")
        else:
            flash("账号或密码错误", "error")
            
    return render_template("login.html", registration_open=(Setting.get("registration_open", "0") == "1"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if Setting.get("registration_open", "0") != "1":
        flash("当前未开放注册", "error")
        return redirect(url_for("login"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        if not USERNAME_RE.match(username) or password == "" or password != confirm:
            flash("填写信息有误", "error")
            return render_template("register.html")
        if User.query.filter(func.lower(User.username) == username.lower()).first():
            flash("该用户名已被注册", "error")
            return render_template("register.html")
        u = User(username=username, role="user", is_super=False)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        flash("注册成功", "success")
        return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

@app.route("/")
@login_required
def dashboard():
    active_month = Setting.get("active_month", datetime.now().strftime("%Y-%m"))
    selected_month = request.args.get("month", active_month)
    
    query = Record.query
    if selected_month != "all":
        query = query.filter((Record.month == selected_month) | (Record.month == None) | (Record.month == ""))
        
    if current_user.role == "admin" or current_user.is_super:
        selected_user = request.args.get("user", "all")
        if selected_user != "all":
            query = query.filter_by(owner=selected_user)
        users = User.query.all()
    else:
        selected_user = current_user.username
        query = query.filter_by(owner=current_user.username)
        users = [current_user]
        
    records = query.all()
    
    all_months_res = db.session.query(Record.month).distinct().all()
    month_options = sorted(list(set([m[0] for m in all_months_res if m[0]] + [active_month])), reverse=True)
    all_agents = [a.name for a in Agent.query.order_by(Agent.id.asc()).all()]
    categories = CATEGORIES

    summary = {a: {c: {'qty': 0, 'amt': 0} for c in categories} for a in all_agents}
    agent_totals = {a: {'qty': 0, 'amt': 0} for a in all_agents}
    category_totals = {c: {'qty': 0, 'amt': 0} for c in categories}
    grand_total = {'qty': 0, 'amt': 0}
    user_summary = {}
    
    if (current_user.role == "admin" or current_user.is_super) and selected_user == "all":
        for u in users:
            user_summary[u.username] = {'qty': 0, 'amt': 0}

    for r in records:
        qty = r.quantity or 0
        amt = qty * (r.price or 0)
        
        agent_name = r.agent if r.agent in summary else "已删除中介"
        if agent_name not in summary:
            summary[agent_name] = {c: {'qty': 0, 'amt': 0} for c in categories}
            agent_totals[agent_name] = {'qty': 0, 'amt': 0}

        if r.category in summary[agent_name]:
            summary[agent_name][r.category]['qty'] += qty
            summary[agent_name][r.category]['amt'] += amt
            
        agent_totals[agent_name]['qty'] += qty
        agent_totals[agent_name]['amt'] += amt
        
        if r.category in category_totals:
            category_totals[r.category]['qty'] += qty
            category_totals[r.category]['amt'] += amt
            
        grand_total['qty'] += qty
        grand_total['amt'] += amt

        if (current_user.role == "admin" or current_user.is_super) and selected_user == "all":
            if r.owner in user_summary:
                user_summary[r.owner]['qty'] += qty
                user_summary[r.owner]['amt'] += amt
        else:
            if current_user.username not in user_summary:
                user_summary[current_user.username] = {'qty': 0, 'amt': 0}
            user_summary[current_user.username]['qty'] += qty
            user_summary[current_user.username]['amt'] += amt

    return render_template("dashboard.html", 
                           records=records, is_admin=(current_user.role == "admin" or current_user.is_super), 
                           users=users, selected_user=selected_user, selected_month=selected_month, active_month=active_month,
                           month_options=month_options, all_agents=all_agents, categories=categories,
                           summary=summary, agent_totals=agent_totals, category_totals=category_totals,
                           grand_total=grand_total, user_summary=user_summary,
                           registration_open=(Setting.get("registration_open", "0") == "1"))

@app.route("/record/add", methods=["POST"])
@login_required
def add_record():
    if current_user.role == "admin" or current_user.is_super:
        owner = request.form.get("owner") or current_user.username
    else:
        owner = current_user.username
    agent = request.form.get("agent", "").strip()
    active_month = Setting.get("active_month", datetime.now().strftime("%Y-%m"))
    
    saved_count = 0
    for cat in CATEGORIES:
        qty_str = request.form.get(f"qty_{cat}")
        if qty_str and int(qty_str) > 0:
            qty = int(qty_str)
            rule = PriceRule.query.filter_by(agent=agent, category=cat).first()
            price = rule.price if rule else 0
            db.session.add(Record(owner=owner, agent=agent, category=cat, quantity=qty, price=price, month=active_month))
            saved_count += 1
    db.session.commit()
    flash("保存成功", "success")
    return redirect(url_for("dashboard"))

@app.route("/record/update_qty/<int:rid>", methods=["POST"])
@login_required
def update_qty(rid):
    rec = Record.query.get_or_404(rid)
    if current_user.role != "admin" and not current_user.is_super and rec.owner != current_user.username:
        return "无权限", 403
    rec.quantity = int(request.form.get("quantity") or 0)
    db.session.commit()
    return redirect(url_for("dashboard"))

@app.route("/record/<int:rid>/delete", methods=["POST"])
@login_required
def delete_record(rid):
    rec = Record.query.get_or_404(rid)
    if current_user.role != "admin" and not current_user.is_super and rec.owner != current_user.username:
        return "无权限", 403
    db.session.delete(rec)
    db.session.commit()
    return redirect(url_for("dashboard"))

@app.route("/record/<int:rid>/price", methods=["POST"])
@login_required
@admin_required
def update_price(rid):
    rec = Record.query.get_or_404(rid)
    rec.price = float(request.form.get("price") or 0)
    db.session.commit()
    return redirect(url_for("dashboard"))

@app.route("/admin/new-month", methods=["POST"])
@login_required
@admin_required
def create_new_month():
    Setting.set("active_month", request.form.get("new_month"))
    return redirect(url_for("dashboard"))

@app.route("/admin/delete-month/<month>")
@login_required
@admin_required
def delete_month(month):
    Record.query.filter_by(month=month).delete()
    db.session.commit()
    return redirect(url_for("dashboard"))

@app.route("/agents", methods=["GET", "POST"])
@login_required
@admin_required
def manage_agents():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if name and not Agent.query.filter_by(name=name).first():
            db.session.add(Agent(name=name))
            db.session.commit()
        return redirect(url_for("manage_agents"))
    return render_template("agents.html", agents=Agent.query.order_by(Agent.id.asc()).all())

@app.route("/agents/force_delete/<int:aid>", methods=["POST", "GET"])
@login_required
@admin_required
def force_delete_agent(aid):
    a = Agent.query.get_or_404(aid)
    PriceRule.query.filter_by(agent=a.name).delete()
    Record.query.filter_by(agent=a.name).update({"agent": f"已删除_{a.name}"})
    db.session.delete(a)
    db.session.commit()
    return redirect(url_for("manage_agents"))

@app.route("/prices", methods=["GET", "POST"])
@login_required
@admin_required
def manage_prices():
    agents = Agent.query.order_by(Agent.id.asc()).all()
    if request.method == "POST":
        agent = request.form.get("agent")
        category = request.form.get("category")
        price = float(request.form.get("price") or 0)
        rule = PriceRule.query.filter_by(agent=agent, category=category).first()
        if rule:
            rule.price = price
        else:
            db.session.add(PriceRule(agent=agent, category=category, price=price))
        db.session.commit()
        return redirect(url_for("manage_prices"))
    rules = {(r.agent, r.category): r.price for r in PriceRule.query.all()}
    return render_template("prices.html", agents=agents, categories=CATEGORIES, rules=rules)

@app.route("/prices/sync", methods=["POST"])
@login_required
@admin_required
def sync_prices():
    category = request.form.get("sync_category")
    price = float(request.form.get("sync_price") or 0)
    for a in Agent.query.all():
        rule = PriceRule.query.filter_by(agent=a.name, category=category).first()
        if rule:
            rule.price = price
        else:
            db.session.add(PriceRule(agent=a.name, category=category, price=price))
    db.session.commit()
    return redirect(url_for("manage_prices"))

@app.route("/admin/users")
@login_required
@admin_required
def manage_users():
    users = User.query.order_by(User.id).all()
    counts = {u.username: Record.query.filter_by(owner=u.username).count() for u in users}
    return render_template("users.html", users=users, counts=counts, current_username=current_user.username, is_super=current_user.is_super)

@app.route("/admin/users/<int:uid>/delete", methods=["POST"])
@login_required
@super_admin_required
def delete_user(uid):
    user = User.query.get_or_404(uid)
    if user.username != current_user.username and not user.is_super:
        Record.query.filter_by(owner=user.username).delete()
        FeeRecord.query.filter_by(owner=user.username).delete()
        DailyExpense.query.filter_by(owner=user.username).delete()
        db.session.delete(user)
        db.session.commit()
    return redirect(url_for("manage_users"))

@app.route("/admin/users/<int:uid>/role", methods=["POST"])
@login_required
@super_admin_required
def toggle_user_role(uid):
    user = User.query.get_or_404(uid)
    if user.username != current_user.username and not user.is_super:
        role = request.form.get("role")
        if role in ["admin", "user"]:
            user.role = role
            db.session.commit()
    return redirect(url_for("manage_users"))

@app.route("/admin/users/<int:uid>/password", methods=["GET", "POST"])
@login_required
@super_admin_required
def change_user_password(uid):
    user = User.query.get_or_404(uid)
    if request.method == "POST":
        user.set_password(request.form.get("new_password", ""))
        db.session.commit()
        return redirect(url_for("manage_users"))
    return render_template("change_password.html", user=user)

# 新增：超级管理员解锁账号路由
@app.route("/admin/users/<int:uid>/unlock", methods=["POST"])
@login_required
@super_admin_required
def unlock_user(uid):
    user = User.query.get_or_404(uid)
    user.is_locked = False
    user.failed_attempts = 0
    db.session.commit()
    flash(f"用户 {user.username} 已成功解锁并重置错误次数。", "success")
    return redirect(url_for("manage_users"))

@app.route("/admin/toggle-registration", methods=["POST"])
@login_required
@admin_required
def toggle_registration():
    current = Setting.get("registration_open", "0")
    Setting.set("registration_open", "0" if current == "1" else "1")
    return redirect(url_for("dashboard"))

@app.route("/export")
@login_required
@admin_required
def export_csv():
    records = Record.query.all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "月份", "所属账号", "中介", "类别", "数量", "价格", "合计", "备注"])
    for r in records:
        writer.writerow([r.id, r.month or "未知", r.owner, r.agent, r.category,
                         r.quantity, r.price, r.total, r.note])
    output.seek(0)
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=monthly_data.csv"})

# ================= 费用清单明细业务 =================
@app.route("/fee_list")
@login_required
def fee_list():
    now = datetime.now()
    current_year = int(request.args.get("year", now.year))
    current_month = int(request.args.get("month", now.month))
    month_str = f"{current_year}-{current_month:02d}"
    _, days_in_month = calendar.monthrange(current_year, current_month)

    if current_user.role == "admin" or current_user.is_super:
        selected_user = request.args.get("user", "all")
        users = User.query.all()
        if selected_user == "all":
            setting_owner = current_user.username
            records = FeeRecord.query.filter(FeeRecord.date.like(f"{month_str}%"), FeeRecord.owner == setting_owner).all()
            daily_expenses = DailyExpense.query.filter_by(month_str=month_str, owner=setting_owner).all()
        else:
            records = FeeRecord.query.filter(FeeRecord.date.like(f"{month_str}%"), FeeRecord.owner == selected_user).all()
            daily_expenses = DailyExpense.query.filter_by(month_str=month_str, owner=selected_user).all()
            setting_owner = selected_user
    else:
        selected_user = current_user.username
        setting_owner = current_user.username
        users = [current_user]
        records = FeeRecord.query.filter(FeeRecord.date.like(f"{month_str}%"), FeeRecord.owner == current_user.username).all()
        daily_expenses = DailyExpense.query.filter_by(month_str=month_str, owner=current_user.username).all()

    record_dict = {r.date: r for r in records}
    daily_dict = {r.row_index: r for r in daily_expenses}
    headers_config = {h.key: h for h in HeaderSetting.query.all()}

    global_last_principal = Setting.get(f"global_last_principal_{setting_owner}_{month_str}", "")
    global_last_hand = Setting.get(f"global_last_hand_{setting_owner}_{month_str}", "")
    month_remark = Setting.get(f"month_remark_{setting_owner}_{month_str}", "")

    return render_template("fee_list.html",
                           is_admin=(current_user.role == "admin" or current_user.is_super),
                           is_super=current_user.is_super,
                           users=users,
                           selected_user=selected_user,
                           year=current_year,
                           month=current_month,
                           month_str=month_str,
                           days_in_month=days_in_month,
                           record_dict=record_dict,
                           daily_dict=daily_dict,
                           config=headers_config,
                           global_last_principal=global_last_principal,
                           global_last_hand=global_last_hand,
                           month_remark=month_remark)

@app.route("/fee_list/save_header", methods=["POST"])
@login_required
@admin_required
def save_header():
    key = request.form.get("key")
    text = request.form.get("text", "").strip()
    color = request.form.get("color")
    bg_color = request.form.get("bg_color")
    
    h = HeaderSetting.query.get(key)
    if not h:
        h = HeaderSetting(key=key)
        db.session.add(h)
    h.text = text if text else None
    h.color = color
    h.bg_color = bg_color
    db.session.commit()
    flash("表头样式已更新", "success")
    return redirect(url_for("fee_list"))

@app.route("/fee_list/save_globals", methods=["POST"])
@login_required
def save_globals():
    data = request.json
    owner = data.get("owner")
    month_str = data.get("month_str")
    gp = data.get("global_last_principal", "")
    gh = data.get("global_last_hand", "")
    
    if not current_user.is_super and owner != current_user.username:
        return jsonify({"status": "error", "msg": "无权限修改"}), 403
    
    Setting.set(f"global_last_principal_{owner}_{month_str}", gp)
    Setting.set(f"global_last_hand_{owner}_{month_str}", gh)
    return jsonify({"status": "success"})

@app.route("/fee_list/save_remark", methods=["POST"])
@login_required
def save_remark():
    owner = request.form.get("owner")
    month_str = request.form.get("month_str")
    remark = request.form.get("remark", "")
    
    if not current_user.is_super and owner != current_user.username:
        flash("无权限修改", "error")
        return redirect(url_for("fee_list", year=month_str[:4], month=int(month_str[5:7]), user=owner))
        
    Setting.set(f"month_remark_{owner}_{month_str}", remark)
    flash("备注已保存", "success")
    return redirect(url_for("fee_list", year=month_str[:4], month=int(month_str[5:7]), user=owner))

@app.route("/fee_list/save", methods=["POST"])
@login_required
def save_fee():
    date = request.form.get("date")
    owner = request.form.get("owner")
    
    if not current_user.is_super and owner != current_user.username:
        flash("无权限修改其他用户的数据！", "error")
        return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7]), user=owner))
    
    rec = FeeRecord.query.filter_by(owner=owner, date=date).first()
    if not rec:
        rec = FeeRecord(owner=owner, date=date)
        db.session.add(rec)

    def parse_f(v):
        if not v or v.strip() == "": return None
        try: return float(v)
        except: return None

    rec.last_month_total_principal = parse_f(request.form.get("last_month_total_principal"))
    rec.last_month_hand = parse_f(request.form.get("last_month_hand"))
    
    rec.total_principal = parse_f(request.form.get("total_principal"))
    rec.daily_principal = parse_f(request.form.get("daily_principal"))
    rec.daily_commission = parse_f(request.form.get("daily_commission"))
    rec.daily_sublet = parse_f(request.form.get("daily_sublet"))
    rec.daily_expense = parse_f(request.form.get("daily_expense"))
    rec.daily_overdue = parse_f(request.form.get("daily_overdue"))
    rec.daily_income = parse_f(request.form.get("daily_income"))
    rec.daily_profit = parse_f(request.form.get("daily_profit"))
    rec.remark = request.form.get("remark", "")

    db.session.commit()
    flash("数据已保存", "success")
    return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7]), user=owner))

@app.route("/fee_list/clear_fee/<string:date>/<string:owner>", methods=["POST"])
@login_required
def clear_fee(date, owner):
    if not current_user.is_super and owner != current_user.username:
        flash("无权限清除", "error")
        return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7]), user=owner))
        
    rec = FeeRecord.query.filter_by(owner=owner, date=date).first()
    if rec:
        db.session.delete(rec)
        db.session.commit()
    flash("已清空该日数据", "success")
    return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7]), user=owner))

@app.route("/fee_list/delete_fee/<string:date>/<string:owner>", methods=["POST"])
@login_required
def delete_fee(date, owner):
    if not current_user.is_super and owner != current_user.username:
        flash("无权限删除", "error")
        return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7])))
        
    rec = FeeRecord.query.filter_by(owner=owner, date=date).first()
    if rec:
        db.session.delete(rec)
        db.session.commit()
    flash("已删除该项记录", "success")
    return redirect(url_for("fee_list", year=date[:4], month=int(date[5:7]), user=owner))

@app.route("/fee_list/delete_month/<int:year>/<int:month>/<string:owner>", methods=["POST"])
@login_required
def delete_month_fee(year, month, owner):
    if not current_user.is_super and owner != current_user.username:
        flash("无权限删除该用户数据", "error")
        return redirect(url_for("fee_list"))
        
    month_str = f"{year}-{month:02d}"
    FeeRecord.query.filter(FeeRecord.owner == owner, FeeRecord.date.like(f"{month_str}%")).delete(synchronize_session=False)
    DailyExpense.query.filter_by(owner=owner, month_str=month_str).delete(synchronize_session=False)
    db.session.commit()
    
    flash(f"已清空 {owner} 在 {month_str} 的所有数据", "success")
    return redirect(url_for("fee_list", year=year, month=month, user=owner))

@app.route("/fee_list/save_daily", methods=["POST"])
@login_required
def save_daily():
    data = request.json
    owner = data.get("owner")
    month_str = data.get("month_str")
    rows = data.get("rows", [])

    if not current_user.is_super and owner != current_user.username:
        return jsonify({"status": "error", "msg": "无权限修改"}), 403

    for r in rows:
        row_idx = r.get("row_index")
        rec = DailyExpense.query.filter_by(owner=owner, month_str=month_str, row_index=row_idx).first()
        if not rec:
            rec = DailyExpense(owner=owner, month_str=month_str, row_index=row_idx)
            db.session.add(rec)
        rec.date_text = r.get("date_text", "")
        rec.note = r.get("note", "")
        try:
            rec.amount = float(r.get("amount")) if r.get("amount") else None
        except:
            rec.amount = None
            
    db.session.commit()
    return jsonify({"status": "success"})

init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=True)
