# SolarSure Live — real-time dashboard for ESP32

## Problem statement

Solar energy systems with multiple meters, battery storage, and AC/DC loads can lack a unified view of energy generation, storage, and consumption. When measurements remain distributed across separate monitoring points, identifying energy imbalances, abnormal readings, and developing faults becomes more difficult.

Same look and pages as your previous dashboard, but **driven by real readings from an ESP32**
instead of simulated numbers. The Overview page has an **ESP32 connection card** that shows,
live, whether the node is connected.

```
ESP32 ──Wi-Fi, HTTP POST every 3 s──▶ Flask server (this PC) ──live stream──▶ browser dashboard
```

## 1. Run the dashboard (Windows)

Double-click **`start_dashboard.bat`** — or in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python backend\app.py
```

It prints your PC's LAN address, e.g. `http://192.168.1.10:8000/api/readings` — **that is the URL the ESP32 posts to.**
Open http://127.0.0.1:8000. Chart.js and the 3D viewer are bundled in `frontend/vendor`, so no internet is needed.

**Allow the ESP32 through the firewall (one time, admin PowerShell):**
```powershell
New-NetFirewallRule -DisplayName "SolarSure 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow
```
The ESP32 and the PC must be on the **same Wi-Fi network** (2.4 GHz for the ESP32).

## 2. Try it without hardware first

With the server running, in a second terminal:
```powershell
python tools\simulate_esp32.py                    # dashboard turns "CONNECTED" (badge: TEST DATA)
python tools\simulate_esp32.py --drop-after 20    # stops after 20 s -> dashboard turns "DISCONNECTED"
```

## 3. Flash the ESP32

1. Arduino IDE → Boards Manager → install **"esp32" by Espressif Systems**, and pick your board (e.g. *ESP32 Dev Module*); libraries: **ArduinoJson 7.x** (and **Adafruit INA219** when you wire sensors).
2. Open `firmware/solarsure_esp32/solarsure_esp32.ino` and set `WIFI_SSID`, `WIFI_PASSWORD`, `SERVER_URL`.
3. Upload. First run uses `SENSOR_MODE = MODE_TEST` (synthetic values, flagged *TEST DATA*) just to prove the connection.
4. Wire an INA219 (SDA→GPIO21, SCL→GPIO22, 3.3 V, GND) across the solar panel and set `SENSOR_MODE = MODE_INA219`.

## How "connected / not connected" works

The server records the arrival time of every reading. The card on the main page shows:

| State | Meaning |
|---|---|
| **ESP32 is connected** (green, pulsing) | A reading arrived within the last 15 s (or 3× the node's send interval, whichever is longer) |
| **ESP32 is disconnected** (red) | It was seen before but nothing arrived recently. Values are dimmed and marked *Last known value* |
| **Waiting for the ESP32** (amber) | Nothing has ever been received; the card shows the exact URL to put in the firmware |
| **Cannot reach the server** (grey) | The browser lost the backend, so node status is unknown |

It also shows device ID, IP, Wi-Fi signal (dBm + bars), last-data age, uptime, send rate and firmware. Every connect,
disconnect, reboot and weak-signal event is logged on **Alerts & Health**. A status chip on every page links there.
Change the timeout with `SOLARSURE_STALE_AFTER` (seconds).

## Pages (each opens in a new tab, as before)

- **Overview** — connection card, live KPIs, live chart (15 min / 1 h / today / 24 h / 7 d), energy flow, 3D preview
- **Building Digital Twin** — your new Blender house model, reacting live to the ESP32 data (see below), plus the colony model
- **Load Control** — live per-room watts, today's kWh per room, relay state (and switching if enabled)
- **Energy Analytics** — today's solar/load/import/export kWh, peaks, 7-day chart, month-to-date bill estimate
- **Alerts & Health** — checklist, node details, event log

## The 3D digital twin (house)

The house model comes from your `solarsunlive.blend` (copy in `assets/`), exported to `frontend/interior.glb`. It is now live:

| 3D object | Behaviour |
|---|---|
| **Solar panels** | Glow brighter as `solar_kw` rises; go dark when the node is disconnected |
| **Wall display** (the "Energy behaviour" board) | Shows live solar / load / grid import / grid export / balance, the ESP32 connection state and a TEST DATA badge. Your original board had fixed demo numbers (3.80 kW etc.); those were removed |
| **TV and floor lamp** | Follow the **Living Room (`r1`)** channel *if your node reports it* (`rooms.r1` watts or `relays.r1`). Without it they stay neutral — they are not guessed from total load |
| **Floating labels** | PV power above the roof, Living Room watts above the TV |

Panel brightness is relative to today's peak by default; set `SOLARSURE_PV_RATED_KW` (e.g. `0.05` for a 50 W panel) to scale it to your array.

To change the model: edit it in Blender, then run
`blender -b assets/solarsunlive.blend --python tools/export_house_glb.py -- frontend/interior.glb`
(Blender 4.x+). Keep the material/object names listed at the top of that script; the dashboard animates them by name.
The colony model (`col.glb`) is unchanged from your previous project and is not animated.

## ESP32 → server JSON

`POST /api/readings` (add header `X-SolarSure-Token` if you set `SOLARSURE_API_TOKEN`):
```json
{ "device_id":"esp32-home", "fw":"1.0.0", "rssi":-61, "uptime_s":120, "interval_ms":3000,
  "solar_kw":1.2, "load_kw":0.8, "solar_v":18.1, "solar_a":66.0,
  "rooms":{"r1":112.0}, "relays":{"r1":true}, "sensors":{"solar":"ok"} }
```
Only `solar_kw` and/or `load_kw` are required. Energy (kWh) is integrated by the server from these power values.
Room ids come from `config/rooms.json` — edit it to match your rooms.

Other endpoints: `GET /api/status`, `/api/snapshot`, `/api/stream` (SSE), `/api/latest`, `/api/readings`,
`/api/history?range=15m|1h|today|24h|7d`, `/api/summary`, `/api/bill`, `/api/events`, `/api/config`.

## Honest limitations

- **Grid import/export are derived** (`load − solar`) unless the node sends `grid_import_kw` and `grid_export_kw` from a real
  grid-side meter. The dashboard labels them *DERIVED*.
- **Relay switching is off by default.** Enable with `SOLARSURE_ENABLE_CONTROL=1`. Anyone on your LAN can then use it, so
  only do this on a trusted network. Switching mains loads must be done with proper rated relays installed by a qualified electrician.
- **Never connect mains to an ESP32.** INA219 is for DC only. For AC use a certified isolated meter (e.g. PZEM-004T)
  and read it in `readMeasurements()`. Validate any sensor against a trusted meter before relying on it.
- For measurements prefer I²C sensors (INA219/ADS1115) over the ESP32's built-in ADC, which is non-linear, and its ADC2 pins don't work while Wi-Fi is on.
- The bill uses **placeholder rates** and is not an official bill.
- Only the house model reacts to live data (panels, wall display, living-room TV/lamp). Other rooms' lights are not modelled, so
  other room channels appear in Load Control but not in 3D. The colony model is static. `assetsfinal1.blend` (the earlier file) was not used.
- Data is stored in `data/solarsure_live.db` (30-day retention). Delete that file to start fresh.
- This uses Flask's built-in server, which is fine for a home/lab LAN.


## 4. Solar ML prediction charts

The Overview page now includes two 15-minute ML charts beneath the existing energy-performance chart:
- **Solar Generation Prediction**: Extra Trees model forecast for the next two hours.
- **Actual vs Predicted Output**: the model curve is drawn ahead of incoming readings; actual ESP32 readings are overlaid as they arrive.

The supplied `solar_generation_model.pkl` is stored in `models/` and loaded by the Flask backend. Install the updated dependencies from `requirements.txt` before starting the server.

**Important model-input note:** the pickle expects 13 inputs (`AMBIENT_TEMPERATURE`, `MODULE_TEMPERATURE`, `IRRADIATION`, time/calendar features and `PLANT_CODE`). The current ESP32 payload only sends electrical readings, not irradiance or temperature. Until those weather sensors or a weather-data source are connected, the forecast endpoint uses an estimated clear-sky irradiance curve and an ambient-temperature default of 28°C. Treat the forecast as an indicative model demonstration, not a weather-aware production forecast. The historical predicted line uses the same estimated inputs.

The model was trained on plant-scale AC power, so its output is normalized to this dashboard's PV capacity. By default, the backend uses the highest solar output seen in the last seven days; if no readings exist yet, it temporarily assumes **1.0 kW**. Set these environment variables to match your installation:
- `SOLARSURE_PV_RATED_KW` — installed PV capacity in kW (recommended when known; overrides auto-scaling).
- `SOLARSURE_FORECAST_AMBIENT_C` — ambient-temperature assumption (default `28`).
- `SOLARSURE_PLANT_CODE` — model plant-code feature (default `1`).

The forecast API is available at `/api/solar-forecast`. It returns 15-minute points and the model name.
