from __future__ import annotations

import os
import sqlite3
import csv
from io import StringIO, BytesIO
from datetime import datetime

from flask import Flask, request, jsonify, session, send_file, render_template

# ========= Einstellungen (Railway: als Variables setzen) =========
APP_SECRET = os.environ.get("APP_SECRET", "change-me-please")
ADMIN_PIN = os.environ.get("ADMIN_PIN", "9999")
DB_PATH = os.environ.get("DB_PATH", "zeiten.db")  # Railway Volume: /data/zeiten.db

app = Flask(__name__, static_folder="static", template_folder="templates")
app.secret_key = APP_SECRET


# ========= Helpers =========
def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    # Ordner für DB sicherstellen (z.B. /data auf Railway)
    db_dir = os.path.dirname(DB_PATH)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)

    conn = db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        pin TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS sites (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        location TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS time_entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        site_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        start_time TEXT,
        end_time TEXT,
        paused_seconds INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        pause_started_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id),
        FOREIGN KEY(site_id) REFERENCES sites(id)
    )
    """)

    conn.commit()
    conn.close()


def require_login() -> bool:
    return "user_id" in session


def require_admin() -> bool:
    return bool(session.get("admin"))


# ========= Seiten =========
@app.get("/")
def home():
    return render_template("index.html")


@app.get("/admin")
def admin_page():
    return render_template("admin.html")


# ========= Auth =========
@app.post("/api/login")
def api_login():
    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    pin = (data.get("pin") or "").strip()

    if not name or not pin:
        return jsonify({"ok": False, "error": "Name und PIN erforderlich"}), 400

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT id, name FROM users WHERE name=? AND pin=?", (name, pin))
    row = cur.fetchone()
    conn.close()

    if not row:
        return jsonify({"ok": False, "error": "Falscher Name oder PIN"}), 401

    session["user_id"] = int(row["id"])
    session["user_name"] = row["name"]
    return jsonify({"ok": True, "user": {"id": int(row["id"]), "name": row["name"]}})


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
def api_me():
    if not require_login():
        return jsonify({"ok": False}), 401
    return jsonify({"ok": True, "user": {"id": session["user_id"], "name": session["user_name"]}})


# ========= Baustellen =========
@app.get("/api/sites")
def api_sites():
    if not require_login():
        return jsonify({"ok": False}), 401

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT id, name, location FROM sites ORDER BY id DESC")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return jsonify({"ok": True, "sites": rows})


# ========= Zeiterfassung =========
def get_or_create_today_entry(user_id: int, site_id: int) -> dict:
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT *
        FROM time_entries
        WHERE user_id=? AND site_id=? AND date=? AND status != 'DONE'
        ORDER BY id DESC
        LIMIT 1
    """, (user_id, site_id, today_str()))
    row = cur.fetchone()

    if row:
        conn.close()
        return dict(row)

    iso = now_iso()
    cur.execute("""
        INSERT INTO time_entries (user_id, site_id, date, status, created_at, updated_at)
        VALUES (?, ?, ?, 'IDLE', ?, ?)
    """, (user_id, site_id, today_str(), iso, iso))
    conn.commit()

    cur.execute("SELECT * FROM time_entries WHERE id=?", (cur.lastrowid,))
    created = dict(cur.fetchone())
    conn.close()
    return created


@app.get("/api/status")
def api_status():
    if not require_login():
        return jsonify({"ok": False}), 401

    user_id = int(session["user_id"])
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT te.*, s.name AS site_name, s.location AS site_location
        FROM time_entries te
        JOIN sites s ON s.id = te.site_id
        WHERE te.user_id=? AND te.date=? AND te.status != 'DONE'
        ORDER BY te.id DESC
        LIMIT 1
    """, (user_id, today_str()))
    row = cur.fetchone()
    conn.close()
    return jsonify({"ok": True, "entry": dict(row) if row else None})


@app.post("/api/start")
def api_start():
    if not require_login():
        return jsonify({"ok": False}), 401

    data = request.get_json(force=True) or {}
    site_id = int(data.get("site_id") or 0)
    if site_id <= 0:
        return jsonify({"ok": False, "error": "Baustelle fehlt"}), 400

    user_id = int(session["user_id"])
    entry = get_or_create_today_entry(user_id, site_id)
    if entry["status"] == "RUNNING":
        return jsonify({"ok": True, "entry": entry})

    iso = now_iso()

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM time_entries WHERE id=? AND user_id=?", (entry["id"], user_id))
    row = cur.fetchone()
    if not row:
        conn.close()
        return jsonify({"ok": False, "error": "Eintrag nicht gefunden"}), 404

    paused_seconds = int(row["paused_seconds"] or 0)
    if row["status"] == "PAUSED" and row["pause_started_at"]:
        t0 = datetime.fromisoformat(row["pause_started_at"])
        t1 = datetime.fromisoformat(iso)
        paused_seconds += int((t1 - t0).total_seconds())

    start_time = row["start_time"] or iso

    cur.execute("""
        UPDATE time_entries
        SET start_time=?, status='RUNNING', pause_started_at=NULL,
            paused_seconds=?, updated_at=?
        WHERE id=?
    """, (start_time, paused_seconds, iso, row["id"]))
    conn.commit()

    cur.execute("SELECT * FROM time_entries WHERE id=?", (row["id"],))
    updated = dict(cur.fetchone())
    conn.close()
    return jsonify({"ok": True, "entry": updated})


@app.post("/api/pause")
def api_pause():
    if not require_login():
        return jsonify({"ok": False}), 401

    data = request.get_json(force=True) or {}
    entry_id = int(data.get("entry_id") or 0)
    if entry_id <= 0:
        return jsonify({"ok": False, "error": "entry_id fehlt"}), 400

    user_id = int(session["user_id"])
    iso = now_iso()

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM time_entries WHERE id=? AND user_id=?", (entry_id, user_id))
    entry = cur.fetchone()
    if not entry:
        conn.close()
        return jsonify({"ok": False, "error": "Eintrag nicht gefunden"}), 404

    if entry["status"] != "RUNNING":
        conn.close()
        return jsonify({"ok": False, "error": "Nur laufende Zeit kann pausiert werden"}), 400

    cur.execute("""
        UPDATE time_entries
        SET status='PAUSED', pause_started_at=?, updated_at=?
        WHERE id=?
    """, (iso, iso, entry_id))
    conn.commit()

    cur.execute("SELECT * FROM time_entries WHERE id=?", (entry_id,))
    updated = dict(cur.fetchone())
    conn.close()
    return jsonify({"ok": True, "entry": updated})


@app.post("/api/stop")
def api_stop():
    if not require_login():
        return jsonify({"ok": False}), 401

    data = request.get_json(force=True) or {}
    entry_id = int(data.get("entry_id") or 0)
    if entry_id <= 0:
        return jsonify({"ok": False, "error": "entry_id fehlt"}), 400

    user_id = int(session["user_id"])
    iso = now_iso()

    conn = db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM time_entries WHERE id=? AND user_id=?", (entry_id, user_id))
    entry = cur.fetchone()
    if not entry:
        conn.close()
        return jsonify({"ok": False, "error": "Eintrag nicht gefunden"}), 404

    paused_seconds = int(entry["paused_seconds"] or 0)
    if entry["status"] == "PAUSED" and entry["pause_started_at"]:
        t0 = datetime.fromisoformat(entry["pause_started_at"])
        t1 = datetime.fromisoformat(iso)
        paused_seconds += int((t1 - t0).total_seconds())

    cur.execute("""
        UPDATE time_entries
        SET end_time=?, status='DONE', pause_started_at=NULL,
            paused_seconds=?, updated_at=?
        WHERE id=?
    """, (iso, paused_seconds, iso, entry_id))
    conn.commit()

    cur.execute("SELECT * FROM time_entries WHERE id=?", (entry_id,))
    updated = dict(cur.fetchone())
    conn.close()
    return jsonify({"ok": True, "entry": updated})


@app.get("/api/today")
def api_today():
    if not require_login():
        return jsonify({"ok": False}), 401

    user_id = int(session["user_id"])
    conn = db()
    cur = conn.cursor()
    cur.execute("""
        SELECT te.*, s.name AS site_name, s.location AS site_location
        FROM time_entries te
        JOIN sites s ON s.id = te.site_id
        WHERE te.user_id=? AND te.date=?
        ORDER BY te.id DESC
    """, (user_id, today_str()))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return jsonify({"ok": True, "entries": rows})


# ========= Admin =========
@app.post("/api/admin/auth")
def admin_auth():
    data = request.get_json(force=True) or {}
    pin = (data.get("pin") or "").strip()
    if pin != ADMIN_PIN:
        return jsonify({"ok": False, "error": "Falscher Admin-PIN"}), 401
    session["admin"] = True
    return jsonify({"ok": True})


@app.post("/api/admin/create_user")
def admin_create_user():
    if not require_admin():
        return jsonify({"ok": False}), 401

    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    pin = (data.get("pin") or "").strip()
    if not name or not pin:
        return jsonify({"ok": False, "error": "Name und PIN erforderlich"}), 400

    conn = db()
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO users (name, pin) VALUES (?, ?)", (name, pin))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "User existiert schon"}), 409

    conn.close()
    return jsonify({"ok": True})


@app.post("/api/admin/create_site")
def admin_create_site():
    if not require_admin():
        return jsonify({"ok": False}), 401

    data = request.get_json(force=True) or {}
    name = (data.get("name") or "").strip()
    location = (data.get("location") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "Baustellenname erforderlich"}), 400

    conn = db()
    cur = conn.cursor()
    cur.execute("INSERT INTO sites (name, location) VALUES (?, ?)", (name, location))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.get("/api/admin/export.csv")
def admin_export_csv():
    if not require_admin():
        return jsonify({"ok": False}), 401

    date_from = request.args.get("from")
    date_to = request.args.get("to")

    where = []
    params = []
    if date_from:
        where.append("te.date >= ?")
        params.append(date_from)
    if date_to:
        where.append("te.date <= ?")
        params.append(date_to)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    conn = db()
    cur = conn.cursor()
    cur.execute(f"""
        SELECT te.date, u.name as user_name, s.name as site_name, s.location as site_location,
               te.start_time, te.end_time, te.paused_seconds, te.status
        FROM time_entries te
        JOIN users u ON u.id = te.user_id
        JOIN sites s ON s.id = te.site_id
        {where_sql}
        ORDER BY te.date DESC, u.name, s.name
    """, params)
    rows = cur.fetchall()
    conn.close()

    sio = StringIO()
    writer = csv.writer(sio)
    writer.writerow(["date", "user", "site", "location", "start_time", "end_time", "paused_seconds", "status"])
    for r in rows:
        writer.writerow([
            r["date"], r["user_name"], r["site_name"], r["site_location"],
            r["start_time"], r["end_time"], r["paused_seconds"], r["status"]
        ])

    data = sio.getvalue().encode("utf-8")
    bio = BytesIO(data)
    bio.seek(0)
    filename = f"export_{date_from or 'all'}_{date_to or 'all'}.csv"
    return send_file(bio, mimetype="text/csv", as_attachment=True, download_name=filename)


# ========= Start =========
if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=True)
