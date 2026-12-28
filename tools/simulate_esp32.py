"""
Pretends to be the ESP32 so you can test the dashboard WITHOUT hardware.

    python tools/simulate_esp32.py                 # sends to http://127.0.0.1:8000
    python tools/simulate_esp32.py --url http://192.168.1.10:8000/api/readings --interval 2
    python tools/simulate_esp32.py --hour 12        # force midday sun (solar panels glow)
    python tools/simulate_esp32.py --drop-after 20  # stops sending after 20 s -> dashboard shows DISCONNECTED

Readings are flagged "simulated": true, so the dashboard marks them as TEST DATA.
Standard library only (no pip install needed).
"""
import argparse
import json
import math
import random
import time
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:8000/api/readings")
ap.add_argument("--interval", type=float, default=3.0, help="seconds between readings")
ap.add_argument("--token", default="")
ap.add_argument("--hour", type=float, default=None, help="pretend it is this hour (e.g. 12) to force daytime solar")
ap.add_argument("--drop-after", type=float, default=0, help="stop sending after N seconds (test offline state)")
args = ap.parse_args()

start = time.time()
relays = {"r1": True, "r2": False, "r3": True, "r4": False, "r5": True, "r6": True}
base_w = {"r1": 112, "r2": 67, "r3": 12, "r4": 450, "r5": 38, "r6": 95}

print(f"Simulating ESP32 -> {args.url} every {args.interval}s (Ctrl+C to stop)")
while True:
    t = time.time() - start
    if args.drop_after and t > args.drop_after:
        print("Simulated power/Wi-Fi loss: no longer sending.")
        time.sleep(3600)
    hour = args.hour if args.hour is not None else (time.localtime().tm_hour + time.localtime().tm_min / 60.0)
    sun = max(0.0, math.sin((hour - 6) / 12 * math.pi))           # 0 at night, 1 at noon
    solar = round(3.8 * sun * (0.9 + 0.1 * random.random()), 3)
    rooms = {k: round(base_w[k] * (0.9 + 0.2 * random.random()), 1) if relays[k] else 0.0 for k in base_w}
    load = round(0.25 + sum(rooms.values()) / 1000.0, 3)
    body = {
        "device_id": "esp32-SIM", "source": "esp32-sim", "simulated": True,
        "fw": "sim-1.0", "chip": "ESP32", "ip": "192.168.1.50",
        "rssi": random.randint(-72, -55), "uptime_s": int(t), "free_heap": random.randint(30000, 38000),
        "interval_ms": int(args.interval * 1000),
        "solar_kw": solar, "load_kw": load, "solar_v": round(17 + 2 * sun, 2), "solar_a": round(solar * 1000 / 18, 2),
        "rooms": rooms, "relays": relays,
        "sensors": {"solar": "ok", "load": "ok"},
    }
    req = urllib.request.Request(args.url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-SolarSure-Token": args.token})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            reply = json.loads(r.read())
            for k, v in (reply.get("relays") or {}).items():
                relays[k] = bool(v)          # obey dashboard relay commands
            print(f"sent solar={solar} kW load={load} kW  -> HTTP {r.status}")
    except Exception as e:
        print("send failed:", e)
    time.sleep(args.interval)
