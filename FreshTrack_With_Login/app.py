import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from functools import wraps

from flask import Flask, request, jsonify, render_template, redirect, url_for, session, flash
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.environ.get("FRESHTRACK_SECRET_KEY", "change-this-development-key-before-deployment")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FRESHTRACK_HTTPS", "0") == "1",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
CORS(app)
DB = Path(__file__).with_name("food_waste.db")


def connect():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS food_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            name TEXT NOT NULL, category TEXT NOT NULL, quantity REAL NOT NULL,
            unit TEXT NOT NULL, expiry_date TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS waste_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            item_name TEXT NOT NULL, quantity REAL NOT NULL, unit TEXT NOT NULL,
            reason TEXT, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        )""")
        # Upgrade databases created by the earlier FreshTrack version.
        for table in ("food_items", "waste_records"):
            cols = [row["name"] for row in c.execute(f"PRAGMA table_info({table})")]
            if "user_id" not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE")


def current_user():
    return session.get("user_id")


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user():
            if request.path.startswith("/api/"):
                return jsonify(error="Please log in to continue."), 401
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


def d(row):
    return dict(row) if row else None


@app.get("/")
def home():
    if not current_user():
        return redirect(url_for("login"))
    return render_template("index.html", user_name=session.get("user_name", "User"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("home"))
    error = ""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            error = "Enter your name and a valid email address."
        elif len(password) < 8:
            error = "Password must contain at least 8 characters."
        else:
            try:
                with connect() as c:
                    first_user = c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
                    cur = c.execute(
                        "INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",
                        (name, email, generate_password_hash(password))
                    )
                    uid = cur.lastrowid
                    # Preserve items from an older single-user demo for its first account.
                    if first_user:
                        c.execute("UPDATE food_items SET user_id=? WHERE user_id IS NULL", (uid,))
                        c.execute("UPDATE waste_records SET user_id=? WHERE user_id IS NULL", (uid,))
                session.clear()
                session["user_id"] = uid
                session["user_name"] = name
                session.permanent = True
                return redirect(url_for("home"))
            except sqlite3.IntegrityError:
                error = "An account with this email already exists."
    return render_template("auth.html", mode="register", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("home"))
    error = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with connect() as c:
            user = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session.permanent = True
            return redirect(url_for("home"))
        error = "Incorrect email or password."
    return render_template("auth.html", mode="login", error=error)


@app.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/api/health")
def health():
    return jsonify(status="ok", message="Food Waste API is running")


@app.get("/api/items")
@login_required
def items():
    with connect() as c:
        rows = c.execute("SELECT * FROM food_items WHERE user_id=? ORDER BY expiry_date", (current_user(),)).fetchall()
    out = []
    for row in rows:
        x = d(row)
        days = (date.fromisoformat(x["expiry_date"]) - date.today()).days
        x["days_left"] = days
        x["status"] = "Expired" if days < 0 else "Expires today" if days == 0 else "Expiring soon" if days <= 7 else "Fresh"
        out.append(x)
    return jsonify(out)


@app.post("/api/items")
@login_required
def add():
    x = request.get_json(silent=True) or {}
    try:
        name = str(x.get("name", "")).strip()
        qty = float(x["quantity"])
        exp = date.fromisoformat(x["expiry_date"])
        if not name or qty <= 0:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        return jsonify(error="Enter a name, positive quantity and valid expiry date."), 400
    with connect() as c:
        cur = c.execute(
            "INSERT INTO food_items(user_id,name,category,quantity,unit,expiry_date) VALUES(?,?,?,?,?,?)",
            (current_user(), name, str(x.get("category", "Other")), qty, str(x.get("unit", "kg")), exp.isoformat())
        )
        row = c.execute("SELECT * FROM food_items WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify(d(row)), 201


@app.put("/api/items/<int:i>")
@login_required
def update(i):
    x = request.get_json(silent=True) or {}
    with connect() as c:
        old = c.execute("SELECT * FROM food_items WHERE id=? AND user_id=?", (i, current_user())).fetchone()
        if not old:
            return jsonify(error="Food item not found."), 404
        try:
            name = str(x.get("name", old["name"])).strip()
            qty = float(x.get("quantity", old["quantity"]))
            exp = date.fromisoformat(str(x.get("expiry_date", old["expiry_date"])))
            if not name or qty <= 0:
                raise ValueError()
        except (ValueError, TypeError):
            return jsonify(error="Invalid food details."), 400
        c.execute(
            "UPDATE food_items SET name=?,category=?,quantity=?,unit=?,expiry_date=? WHERE id=? AND user_id=?",
            (name, x.get("category", old["category"]), qty, x.get("unit", old["unit"]), exp.isoformat(), i, current_user())
        )
        row = c.execute("SELECT * FROM food_items WHERE id=?", (i,)).fetchone()
    return jsonify(d(row))


@app.delete("/api/items/<int:i>")
@login_required
def delete(i):
    with connect() as c:
        cur = c.execute("DELETE FROM food_items WHERE id=? AND user_id=?", (i, current_user()))
    return (jsonify(message="Deleted"), 200) if cur.rowcount else (jsonify(error="Not found"), 404)


@app.get("/api/alerts")
@login_required
def alerts():
    today = date.today()
    end = today + timedelta(days=7)
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM food_items WHERE user_id=? AND expiry_date<=? ORDER BY expiry_date",
            (current_user(), end.isoformat())
        ).fetchall()
    out = []
    for row in rows:
        x = d(row)
        n = (date.fromisoformat(x["expiry_date"]) - today).days
        x["days_left"] = n
        x["status"] = "Expired" if n < 0 else "Expires today" if n == 0 else "Expiring soon"
        out.append(x)
    return jsonify(out)


@app.get("/api/stats")
@login_required
def stats():
    today = date.today().isoformat()
    end = (date.today() + timedelta(days=7)).isoformat()
    uid = current_user()
    with connect() as c:
        total = c.execute("SELECT COUNT(*) FROM food_items WHERE user_id=?", (uid,)).fetchone()[0]
        expired = c.execute("SELECT COUNT(*) FROM food_items WHERE user_id=? AND expiry_date<?", (uid, today)).fetchone()[0]
        soon = c.execute("SELECT COUNT(*) FROM food_items WHERE user_id=? AND expiry_date>=? AND expiry_date<=?", (uid, today, end)).fetchone()[0]
        waste = c.execute("SELECT COALESCE(SUM(quantity),0) FROM waste_records WHERE user_id=?", (uid,)).fetchone()[0]
    return jsonify(total_items=total, expired_items=expired, expiring_soon=soon, total_wasted=waste)


@app.get("/api/waste")
@login_required
def waste_list():
    with connect() as c:
        rows = c.execute("SELECT * FROM waste_records WHERE user_id=? ORDER BY recorded_at DESC", (current_user(),)).fetchall()
    return jsonify([d(row) for row in rows])


@app.post("/api/waste")
@login_required
def waste_add():
    x = request.get_json(silent=True) or {}
    try:
        item_id = int(x["item_id"])
        qty = float(x["quantity"])
    except (ValueError, TypeError, KeyError):
        return jsonify(error="Choose an item and enter quantity."), 400
    if qty <= 0:
        return jsonify(error="Quantity must be positive."), 400
    with connect() as c:
        item = c.execute("SELECT * FROM food_items WHERE id=? AND user_id=?", (item_id, current_user())).fetchone()
        if not item:
            return jsonify(error="Food item not found."), 404
        if qty > item["quantity"]:
            return jsonify(error="Waste quantity exceeds available stock."), 400
        c.execute(
            "INSERT INTO waste_records(user_id,item_name,quantity,unit,reason) VALUES(?,?,?,?,?)",
            (current_user(), item["name"], qty, item["unit"], str(x.get("reason", "")))
        )
        remaining = item["quantity"] - qty
        if remaining <= 0:
            c.execute("DELETE FROM food_items WHERE id=? AND user_id=?", (item_id, current_user()))
        else:
            c.execute("UPDATE food_items SET quantity=? WHERE id=? AND user_id=?", (remaining, item_id, current_user()))
    return jsonify(message="Waste saved and inventory updated."), 201


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
