"""
SolarSure Live - real-time monitoring backend for an ESP32 sensor node.

Data flow:
    ESP32  --HTTP POST /api/readings every few seconds-->  this server
    this server  --Server-Sent Events /api/stream-->  dashboard (browser)

The ESP32 is considered CONNECTED while readings keep arriving. If nothing
has been received for `stale_after` seconds it is shown as DISCONNECTED.
No simulated data is generated here.
"""
import json
import math
import os
import socket
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
DB_PATH = Path(os.environ.get("SOLARSURE_DB", ROOT / "data" / "solarsure_live.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("PORT", "8000"))
API_TOKEN = os.environ.get("SOLARSURE_API_TOKEN", "")
# A node is "connected" if its last reading is newer than this many seconds
# (automatically raised to 3x the node's own send interval).
STALE_AFTER = float(os.environ.get("SOLARSURE_STALE_AFTER", "15"))
# Largest gap (s) between two readings that is still integrated into kWh.
MAX_GAP = float(os.environ.get("SOLARSURE_MAX_GAP", "30"))
RETENTION_DAYS = int(os.environ.get("SOLARSURE_RETENTION_DAYS", "30"))
# Relay control from the dashboard is OFF unless explicitly enabled.
CONTROL_ENABLED = os.environ.get("SOLARSURE_ENABLE_CONTROL", "0") == "1"
# Rated PV peak (kW) used to scale the 3D solar-panel glow. 0 = auto (relative to today's peak).
PV_RATED_KW = float(os.environ.get("SOLARSURE_PV_RATED_KW", "0"))

# PLACEHOLDER tariff. Replace with your real tariff before trusting any bill figure.
IMPORT_RATE = float(os.environ.get("SOLARSURE_IMPORT_RATE", "7.0"))
EXPORT_CREDIT = float(os.environ.get("SOLARSURE_EXPORT_CREDIT", "3.0"))
FIXED_CHARGES = float(os.environ.get("SOLARSURE_FIXED_CHARGES", "200.0"))

try:
    ROOMS = json.loads((ROOT / "config" / "rooms.json").read_text(encoding="utf-8"))
except Exception:
    ROOMS = []
ROOM_IDS = {r["id"] for r in ROOMS}

app = Flask(__name__, static_folder=str(FRONTEND), static_url_path="")
app.config["JSON_SORT_KEYS"] = False


# --------------------------------------------------------------------------- DB
def connect_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect_db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                solar_kw REAL, load_kw REAL,
                grid_import_kw REAL, grid_export_kw REAL,
                grid_derived INTEGER NOT NULL DEFAULT 0,
                solar_v REAL, solar_a REAL, load_v REAL, load_a REAL,
                source TEXT, device_id TEXT, rssi INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_readings_ts ON readings(ts);
            CREATE TABLE IF NOT EXISTS daily_energy (
                day TEXT PRIMARY KEY,
                solar_kwh REAL NOT NULL DEFAULT 0, load_kwh REAL NOT NULL DEFAULT 0,
                import_kwh REAL NOT NULL DEFAULT 0, export_kwh REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS room_energy (
                day TEXT NOT NULL, room_id TEXT NOT NULL, kwh REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (day, room_id)
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL, level TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS relay_cmd (
                room_id TEXT PRIMARY KEY, desired INTEGER NOT NULL, updated REAL NOT NULL
            );
            """
        )


init_db()


# ------------------------------------------------------------- shared in-memory
class Hub:
    """Wakes every open SSE stream when something changes."""

    def __init__(self):
        self.cond = threading.Condition()
        self.version = 0

    def bump(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()


HUB = Hub()
LOCK = threading.RLock()
DEVICE = {}          # last known node info (persisted in kv table)
LAST_VALS = {}       # previous sample, used for kWh integration
RECENT = deque(maxlen=600)   # receive timestamps, for readings/min
LAST_STATE = {"v": None}


def load_device():
    with connect_db() as c:
        row = c.execute("SELECT value FROM kv WHERE key='device'").fetchone()
    if row:
        try:
            DEVICE.update(json.loads(row["value"]))
        except Exception:
            pass


load_device()


def log_event(level, kind, message, ts=None):
    with connect_db() as c:
        c.execute(
            "INSERT INTO events (ts, level, kind, message) VALUES (?,?,?,?)",
            (ts or time.time(), level, kind, message),
        )


# ----------------------------------------------------------------- status logic
def stale_limit():
    interval_s = float(DEVICE.get("interval_ms") or 0) / 1000.0
    return max(STALE_AFTER, 3.0 * interval_s)


def device_status(now=None):
    now = now or time.time()
    last = DEVICE.get("last_seen")
    if not last:
        state, age = "waiting", None
    else:
        age = max(0.0, now - last)
        state = "online" if age <= stale_limit() else "offline"
    recent = sum(1 for t in RECENT if now - t <= 60)
    return {
        "state": state,
        "age_s": None if age is None else round(age, 1),
        "last_seen": last,
        "first_seen": DEVICE.get("first_seen"),
        "stale_after_s": stale_limit(),
        "device_id": DEVICE.get("device_id"),
        "ip": DEVICE.get("ip"),
        "rssi": DEVICE.get("rssi"),
        "fw": DEVICE.get("fw"),
        "chip": DEVICE.get("chip"),
        "uptime_s": DEVICE.get("uptime_s"),
        "free_heap": DEVICE.get("free_heap"),
        "interval_ms": DEVICE.get("interval_ms"),
        "source": DEVICE.get("source"),
        "simulated": bool(DEVICE.get("simulated")),
        "sensors": DEVICE.get("sensors"),
        "readings_total": DEVICE.get("count", 0),
        "readings_per_min": recent,
    }


def check_transition():
    """Log online/offline transitions (called from ingest and from the monitor thread)."""
    with LOCK:
        st = device_status()["state"]
        prev = LAST_STATE["v"]
        if prev == st:
            return
        LAST_STATE["v"] = st
        if prev is None and st == "waiting":
            return
        who = DEVICE.get("device_id") or "ESP32"
        if st == "online":
            log_event("ok", "device_online", f"{who} connected and sending data.")
        elif st == "offline":
            log_event("error", "device_offline",
                      f"{who} stopped sending data (no reading for {stale_limit():.0f}s).")
    HUB.bump()


def relay_view():
    """Per-room view: live watts reported by node + relay state (reported/desired)."""
    with connect_db() as c:
        desired = {r["room_id"]: bool(r["desired"]) for r in c.execute("SELECT * FROM relay_cmd")}
    watts = DEVICE.get("room_watts") or {}
    reported = DEVICE.get("relays") or {}
    out = {}
    for r in ROOMS:
        rid = r["id"]
        out[rid] = {
            "watts": watts.get(rid),
            "relay_reported": reported.get(rid),
            "relay_desired": desired.get(rid),
        }
    return out


def latest_row():
    with connect_db() as c:
        row = c.execute("SELECT * FROM readings ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def snapshot():
    return {
        "server_time": time.time(),
        "status": device_status(),
        "latest": latest_row(),
        "rooms": relay_view(),
    }


# ---------------------------------------------------------------------- ingest
def num(data, key, lo=0.0, hi=1e5):
    """Optional numeric field -> float|None; raises ValueError if present but invalid."""
    if key not in data or data[key] is None:
        return None
    v = float(data[key])
    if not math.isfinite(v) or v < lo or v > hi:
        raise ValueError(f"{key} out of range")
    return v


def local_day(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _integrate(prev, cur, key):
    a, b = prev.get(key), cur.get(key)
    if a is None or b is None:
        return 0.0
    return (a + b) / 2.0


@app.post("/api/readings")
def add_reading():
    if API_TOKEN and request.headers.get("X-SolarSure-Token", "") != API_TOKEN:
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Expected JSON body"}), 400

    try:
        solar = num(data, "solar_kw")
        load = num(data, "load_kw")
        imp = num(data, "grid_import_kw")
        exp = num(data, "grid_export_kw")
        solar_v, solar_a = num(data, "solar_v", 0, 1000), num(data, "solar_a", -1000, 1000)
        load_v, load_a = num(data, "load_v", 0, 1000), num(data, "load_a", -1000, 1000)
        rssi = data.get("rssi")
        rssi = int(rssi) if rssi is not None else None
    except (TypeError, ValueError) as e:
        return jsonify({"error": f"Invalid numeric field: {e}"}), 400
    if solar is None and load is None:
        return jsonify({"error": "Send at least solar_kw or load_kw"}), 400

    # Grid flow: use real meter values if the node sends both, else derive from the balance.
    derived = 0
    if imp is None or exp is None:
        if solar is not None and load is not None:
            imp, exp, derived = max(0.0, load - solar), max(0.0, solar - load), 1
        else:
            imp = exp = None

    rooms_w = {}
    if isinstance(data.get("rooms"), dict):
        for k, v in data["rooms"].items():
            if k in ROOM_IDS:
                try:
                    w = float(v)
                    if math.isfinite(w) and 0 <= w <= 1e6:
                        rooms_w[k] = w
                except (TypeError, ValueError):
                    pass
    relays = {}
    if isinstance(data.get("relays"), dict):
        relays = {k: bool(v) for k, v in data["relays"].items() if k in ROOM_IDS}

    now = time.time()
    cur = {"solar": solar, "load": load, "imp": imp, "exp": exp}
    device_id = str(data.get("device_id") or "esp32")[:40]
    source = str(data.get("source") or "esp32")[:40]

    with LOCK:
        prev = LAST_VALS.get("v")
        dt = (now - prev["ts"]) if prev else None
        day = local_day(now)
        with connect_db() as c:
            c.execute(
                """INSERT INTO readings (ts, solar_kw, load_kw, grid_import_kw, grid_export_kw,
                   grid_derived, solar_v, solar_a, load_v, load_a, source, device_id, rssi)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (now, solar, load, imp, exp, derived, solar_v, solar_a, load_v, load_a,
                 source, device_id, rssi),
            )
            if prev and dt is not None and 0 < dt <= MAX_GAP:
                inc = {k: _integrate(prev, cur, k) * dt / 3600.0 for k in cur}
                c.execute("INSERT OR IGNORE INTO daily_energy (day) VALUES (?)", (day,))
                c.execute(
                    """UPDATE daily_energy SET solar_kwh=solar_kwh+?, load_kwh=load_kwh+?,
                       import_kwh=import_kwh+?, export_kwh=export_kwh+? WHERE day=?""",
                    (inc["solar"], inc["load"], inc["imp"], inc["exp"], day),
                )
                pw = prev.get("rooms", {})
                for rid, w in rooms_w.items():
                    if rid in pw:
                        kwh = (pw[rid] + w) / 2.0 / 1000.0 * dt / 3600.0
                        c.execute("INSERT OR IGNORE INTO room_energy (day, room_id) VALUES (?,?)", (day, rid))
                        c.execute("UPDATE room_energy SET kwh=kwh+? WHERE day=? AND room_id=?", (kwh, day, rid))
        LAST_VALS["v"] = {**cur, "ts": now, "rooms": rooms_w}

        # --- device bookkeeping
        new_uptime = data.get("uptime_s")
        old_uptime = DEVICE.get("uptime_s")
        if new_uptime is not None and old_uptime is not None and float(new_uptime) + 5 < float(old_uptime):
            log_event("warn", "device_reboot", f"{device_id} restarted (uptime reset).")
        if rssi is not None and rssi <= -80 and (now - DEVICE.get("weak_logged", 0)) > 600:
            log_event("warn", "weak_wifi", f"Weak Wi-Fi signal at the node ({rssi} dBm).")
            DEVICE["weak_logged"] = now

        DEVICE.update({
            "last_seen": now,
            "first_seen": DEVICE.get("first_seen") or now,
            "device_id": device_id,
            "ip": data.get("ip") or request.remote_addr,
            "rssi": rssi,
            "fw": str(data.get("fw") or "")[:30] or DEVICE.get("fw"),
            "chip": str(data.get("chip") or "ESP32")[:20],
            "uptime_s": new_uptime,
            "free_heap": data.get("free_heap"),
            "interval_ms": data.get("interval_ms"),
            "source": source,
            "simulated": bool(data.get("simulated")),
            "sensors": data.get("sensors") if isinstance(data.get("sensors"), dict) else DEVICE.get("sensors"),
            "count": int(DEVICE.get("count", 0)) + 1,
            "room_watts": rooms_w,
            "relays": relays or DEVICE.get("relays") or {},
        })
        RECENT.append(now)
        with connect_db() as c:
            c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES ('device', ?)",
                      (json.dumps(DEVICE),))
        check_transition()
    HUB.bump()

    # Reply tells the node which relays the dashboard wants (only when control is enabled).
    resp = {"ok": True, "server_time": now}
    if CONTROL_ENABLED:
        with connect_db() as c:
            resp["relays"] = {r["room_id"]: bool(r["desired"]) for r in c.execute("SELECT * FROM relay_cmd")}
    return jsonify(resp), 201


# ------------------------------------------------------------------ read APIs
@app.get("/api/health")
def health():
    return jsonify({"ok": True, "service": "SolarSure Live API", "server_time": time.time()})


@app.get("/api/status")
def status():
    return jsonify(device_status())


@app.get("/api/latest")
def latest():
    row = latest_row()
    if not row:
        return jsonify({"available": False})
    return jsonify({"available": True, **row})


@app.get("/api/readings")
def readings():
    limit = min(max(int(request.args.get("limit", "100")), 1), 2000)
    with connect_db() as c:
        rows = c.execute("SELECT * FROM readings ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return jsonify([dict(r) for r in reversed(rows)])


RANGES = {  # name -> (window seconds or None for 'today', bucket seconds)
    "15m": (900, 3), "1h": (3600, 10), "today": (None, 60), "24h": (86400, 120), "7d": (7 * 86400, 900),
}


@app.get("/api/history")
def history():
    name = request.args.get("range", "today")
    if name not in RANGES:
        return jsonify({"error": "range must be one of " + ", ".join(RANGES)}), 400
    window, bucket = RANGES[name]
    now = time.time()
    if window is None:
        since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    else:
        since = now - window
    with connect_db() as c:
        rows = c.execute(
            """SELECT CAST(ts/? AS INTEGER)*? AS b, AVG(solar_kw), AVG(load_kw),
                      AVG(grid_import_kw), AVG(grid_export_kw)
               FROM readings WHERE ts>=? GROUP BY b ORDER BY b""",
            (bucket, bucket, since),
        ).fetchall()
    pts = [[int(r[0] * 1000)] + [None if v is None else round(v, 4) for v in r[1:]] for r in rows]
    return jsonify({"range": name, "since": since, "bucket_s": bucket, "now": now, "points": pts})


@app.get("/api/summary")
def summary():
    today = local_day(time.time())
    days = [(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    with connect_db() as c:
        de = {r["day"]: dict(r) for r in c.execute(
            "SELECT * FROM daily_energy WHERE day>=?", (days[0],))}
        rooms = {r["room_id"]: r["kwh"] for r in c.execute(
            "SELECT * FROM room_energy WHERE day=?", (today,))}
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        pk_load = c.execute("SELECT load_kw, ts FROM readings WHERE ts>=? AND load_kw IS NOT NULL "
                            "ORDER BY load_kw DESC LIMIT 1", (start,)).fetchone()
        pk_solar = c.execute("SELECT solar_kw, ts FROM readings WHERE ts>=? AND solar_kw IS NOT NULL "
                             "ORDER BY solar_kw DESC LIMIT 1", (start,)).fetchone()
    zero = {"solar_kwh": 0, "load_kwh": 0, "import_kwh": 0, "export_kwh": 0}
    week = [{"day": d, **{k: round(de.get(d, zero)[k], 4) for k in zero}} for d in days]
    return jsonify({
        "today": week[-1],
        "week": week,
        "rooms_today": {k: round(v, 4) for k, v in rooms.items()},
        "peak_load": {"kw": pk_load[0], "ts": pk_load[1]} if pk_load else None,
        "peak_solar": {"kw": pk_solar[0], "ts": pk_solar[1]} if pk_solar else None,
    })


@app.get("/api/bill")
def bill():
    """Month-to-date estimate from integrated energy. PLACEHOLDER tariff - not an official bill."""
    start = os.environ.get("SOLARSURE_BILL_START") or datetime.now().strftime("%Y-%m-01")
    with connect_db() as c:
        r = c.execute(
            "SELECT COALESCE(SUM(import_kwh),0) i, COALESCE(SUM(export_kwh),0) e, COUNT(*) n "
            "FROM daily_energy WHERE day>=?", (start,)).fetchone()
    if not r["n"]:
        return jsonify({"available": False, "message": "No energy recorded yet in this billing period."})
    imp, exp = r["i"], r["e"]
    est = max(0.0, imp * IMPORT_RATE - exp * EXPORT_CREDIT + FIXED_CHARGES)
    return jsonify({
        "available": True, "period_start": start,
        "import_kwh": round(imp, 3), "export_kwh": round(exp, 3),
        "import_rate": IMPORT_RATE, "export_credit_rate": EXPORT_CREDIT, "fixed_charges": FIXED_CHARGES,
        "estimated_amount": round(est, 2),
        "tariff_status": "PLACEHOLDER RATES - NOT AN OFFICIAL BILL",
    })


@app.get("/api/events")
def events():
    limit = min(max(int(request.args.get("limit", "50")), 1), 500)
    with connect_db() as c:
        rows = c.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return jsonify([dict(r) for r in rows])


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


@app.get("/api/config")
def config():
    ip = lan_ip()
    return jsonify({
        "stale_after_s": STALE_AFTER, "lan_ip": ip, "port": PORT,
        "ingest_url": f"http://{ip}:{PORT}/api/readings",
        "token_required": bool(API_TOKEN), "control_enabled": CONTROL_ENABLED, "pv_rated_kw": PV_RATED_KW,
        "rooms": ROOMS,
        "tariff": {"import": IMPORT_RATE, "export_credit": EXPORT_CREDIT, "fixed": FIXED_CHARGES},
    })


@app.post("/api/relays/<room_id>")
def set_relay(room_id):
    if not CONTROL_ENABLED:
        return jsonify({"error": "Relay control is disabled. Start the server with SOLARSURE_ENABLE_CONTROL=1."}), 403
    if room_id not in ROOM_IDS:
        return jsonify({"error": "Unknown room"}), 404
    body = request.get_json(silent=True) or {}
    if "on" not in body:
        return jsonify({"error": "Body must be {\"on\": true|false}"}), 400
    with connect_db() as c:
        c.execute("INSERT OR REPLACE INTO relay_cmd (room_id, desired, updated) VALUES (?,?,?)",
                  (room_id, 1 if body["on"] else 0, time.time()))
    log_event("info", "relay_cmd", f"Dashboard requested {room_id} {'ON' if body['on'] else 'OFF'}.")
    HUB.bump()
    return jsonify({"ok": True})


# ------------------------------------------------------------------ live stream
@app.get("/api/snapshot")
def snapshot_api():
    return jsonify(snapshot())



@app.get("/api/stream")
def stream():
    def gen():
        last = -1
        yield "retry: 2000\n\n"
        while True:
            with HUB.cond:
                if HUB.version == last:
                    HUB.cond.wait(timeout=2.0)
                last = HUB.version
            yield f"event: state\ndata: {json.dumps(snapshot())}\n\n"

    return Response(gen(), mimetype="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})




# --------------------------------------------------------- solar ML forecast
MODEL_PATH = ROOT / "models" / "solar_generation_model.pkl"
_SOLAR_MODEL = None
_SOLAR_MODEL_ERROR = None
try:
    import pickle
    with MODEL_PATH.open("rb") as _model_file:
        _SOLAR_MODEL = pickle.load(_model_file)
except Exception as _model_exc:
    _SOLAR_MODEL_ERROR = str(_model_exc)


def _solar_model_kw(ts, rated_kw):
    """Run the supplied ExtraTrees model with documented, estimated weather inputs.
    The model's training target is plant-scale watts; normalize to this dashboard's
    PV rating. Irradiance is a clear-sky estimate because no weather sensor/API is wired.
    """
    if _SOLAR_MODEL is None:
        raise RuntimeError(_SOLAR_MODEL_ERROR or "Solar model is unavailable")
    dt = datetime.fromtimestamp(ts)
    hour = dt.hour + dt.minute / 60.0
    # Smooth daylight profile; near-zero outside the daylight window.
    daylight = max(0.0, math.sin(math.pi * (hour - 6.0) / 12.0))
    irradiation = min(1.0, 0.92 * daylight)
    ambient = float(os.environ.get("SOLARSURE_FORECAST_AMBIENT_C", "28"))
    module = ambient + 18.0 * irradiation
    features = {
        "AMBIENT_TEMPERATURE": ambient,
        "MODULE_TEMPERATURE": module,
        "IRRADIATION": irradiation,
        "HOUR": dt.hour,
        "MINUTE": dt.minute,
        "DAY": dt.day,
        "MONTH": dt.month,
        "DAY_OF_YEAR": dt.timetuple().tm_yday,
        "HOUR_SIN": math.sin(2 * math.pi * hour / 24.0),
        "HOUR_COS": math.cos(2 * math.pi * hour / 24.0),
        "MONTH_SIN": math.sin(2 * math.pi * dt.month / 12.0),
        "MONTH_COS": math.cos(2 * math.pi * dt.month / 12.0),
        "PLANT_CODE": float(os.environ.get("SOLARSURE_PLANT_CODE", "1")),
    }
    names = list(getattr(_SOLAR_MODEL, "feature_names_in_", features.keys()))
    raw_w = float(_SOLAR_MODEL.predict([[features[n] for n in names]])[0])
    # This model was trained on plant AC power in watts. Normalize its ~25 kW
    # reference-plant scale to the configured/observed PV capacity of this system.
    return max(0.0, raw_w / 25000.0 * rated_kw)


@app.get("/api/solar-forecast")
def solar_forecast():
    if _SOLAR_MODEL is None:
        return jsonify({"available": False, "error": _SOLAR_MODEL_ERROR or "Model not loaded"}), 503
    now = time.time()
    start = now - 24 * 3600
    with connect_db() as c:
        peak = c.execute(
            "SELECT MAX(solar_kw) FROM readings WHERE ts>=? AND solar_kw IS NOT NULL",
            (now - 7 * 86400,),
        ).fetchone()[0]
        actual_rows = c.execute(
            """SELECT CAST(ts/900 AS INTEGER)*900 AS b, AVG(solar_kw)
               FROM readings WHERE ts>=? AND solar_kw IS NOT NULL
               GROUP BY b ORDER BY b""", (start,)
        ).fetchall()
    configured_rating = float(os.environ.get("SOLARSURE_PV_RATED_KW", "0"))
    rated_kw = configured_rating if configured_rating > 0 else (max(float(peak or 0), 0.1) if peak else 1.0)
    # Build 15-minute predicted points over the previous day and next two hours.
    first = int(start // 900) * 900
    future_end = int((now + 2 * 3600) // 900 + 1) * 900
    predicted = []
    for ts in range(first, future_end + 1, 900):
        predicted.append({"x": ts * 1000, "y": round(_solar_model_kw(ts, rated_kw), 4)})
    actual = [{"x": int(r[0]) * 1000, "y": round(float(r[1]), 4)} for r in actual_rows]
    # Upcoming 2 hours, 15-minute bars.
    next_points = [p for p in predicted if p["x"] >= int(now // 900) * 900 * 1000]
    return jsonify({
        "available": True, "model": type(_SOLAR_MODEL).__name__,
        "interval_minutes": 15, "rated_capacity_kw": round(rated_kw, 3),
        "prediction": next_points, "predicted_series": predicted,
        "actual_series": actual, "server_time": now,
        "weather_inputs": "estimated clear-sky irradiance and configurable ambient temperature",
    })


# ----------------------------------------------------------------------- pages
@app.get("/")
def home():
    return send_from_directory(FRONTEND, "index.html")


@app.get("/panel/<name>")
def panel(name):
    if name not in {"loads", "analytics", "health"}:
        abort(404)
    return send_from_directory(FRONTEND, f"{name}.html")


@app.get("/house-twin")
@app.get("/colony-twin")
def twin():
    return send_from_directory(FRONTEND, "twin.html")


@app.after_request
def no_cache_api(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------------- monitor
def monitor():
    last_prune = 0
    while True:
        time.sleep(1.0)
        try:
            check_transition()
            if time.time() - last_prune > 3600:
                last_prune = time.time()
                cutoff = time.time() - RETENTION_DAYS * 86400
                with connect_db() as c:
                    c.execute("DELETE FROM readings WHERE ts<?", (cutoff,))
                    c.execute("DELETE FROM events WHERE ts<?", (cutoff,))
        except Exception as e:  # never let the monitor die
            print("monitor error:", e)


def start_monitor():
    t = threading.Thread(target=monitor, daemon=True)
    t.start()


if __name__ == "__main__":
    start_monitor()
    ip = lan_ip()
    print("\n  SolarSure Live is running")
    print(f"  Dashboard (this PC):      http://127.0.0.1:{PORT}")
    print(f"  Dashboard (other devices): http://{ip}:{PORT}")
    print(f"  ESP32 must POST to:     http://{ip}:{PORT}/api/readings")
    print(f"  Node counts as offline after {STALE_AFTER:.0f}s without data")
    print(f"  Relay control: {'ENABLED' if CONTROL_ENABLED else 'disabled'}\n")
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)
