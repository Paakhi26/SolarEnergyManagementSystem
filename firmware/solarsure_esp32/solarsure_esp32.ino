/*
  SolarSure Live - ESP32 firmware
  -------------------------------
  Sends a JSON reading to the SolarSure dashboard every SEND_INTERVAL_MS.
  The dashboard shows "ESP32 CONNECTED" while these keep arriving, and
  "DISCONNECTED" a few seconds after they stop.

  Board:     any ESP32 dev board (ESP32 DevKit, NodeMCU-32S, ...)
             Arduino IDE -> Boards Manager -> "esp32" by Espressif Systems
  Libraries (Library Manager):
      ArduinoJson   by Benoit Blanchon   (version 7.x)
      Adafruit INA219                    (only if SENSOR_MODE == MODE_INA219)

  FIRST RUN: leave SENSOR_MODE = MODE_TEST. The node then sends clearly-flagged TEST values
  so you can prove Wi-Fi + server connectivity before wiring any sensors. The dashboard
  labels these "TEST DATA". Switch to MODE_INA219 once sensors are wired.

  SAFETY: never connect mains voltage to an ESP32 pin. Measure AC only with a certified,
  isolated meter module (e.g. PZEM-004T) or a properly rated isolated sensor, installed by
  a qualified electrician. INA219 is for DC (solar panel / battery side, max 26 V bus).
*/
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>

#ifndef LED_BUILTIN
  #define LED_BUILTIN 2             // most ESP32 DevKit boards: blue LED on GPIO2 (active HIGH)
#endif

// ============================ SETTINGS ============================
const char* WIFI_SSID     = "YOUR_WIFI_NAME";        // 2.4 GHz network (ESP32 has no 5 GHz)
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
// The dashboard prints this URL when it starts (your PC's LAN IPv4, port 8000).
const char* SERVER_URL    = "http://192.168.1.10:8000/api/readings";
const char* API_TOKEN     = "";            // must match SOLARSURE_API_TOKEN if you set one
const char* DEVICE_ID     = "esp32-home";
const char* FW_VERSION    = "1.0.0";

#define SEND_INTERVAL_MS  3000UL

#define MODE_TEST    0
#define MODE_INA219  1
#define SENSOR_MODE  MODE_TEST

// INA219 wiring (ESP32 default I2C): SDA -> GPIO21, SCL -> GPIO22, VCC 3.3 V, GND.
// Solar INA219 at address 0x40 (default). Optional DC-load INA219 at 0x41 (solder A0 jumper).
#define I2C_SDA  21
#define I2C_SCL  22
#define HAVE_LOAD_INA219  0

// Optional relays (one per room id from config/rooms.json). Terminate the list with {nullptr, 0}.
// Use GPIO numbers, e.g.:  {"r1", 25}, {"r2", 26},
// Relays are ONLY switched if the server was started with SOLARSURE_ENABLE_CONTROL=1.
struct Relay { const char* id; uint8_t pin; };
Relay RELAYS[] = {
  {nullptr, 0}
};
#define RELAY_ACTIVE_LOW  true
// ==================================================================

#if SENSOR_MODE == MODE_INA219
  #include <Wire.h>
  #include <Adafruit_INA219.h>
  Adafruit_INA219 inaSolar(0x40);
  #if HAVE_LOAD_INA219
    Adafruit_INA219 inaLoad(0x41);
  #endif
  bool solarOk = false, loadOk = false;
#endif

struct Measurements {
  bool  hasSolar = false, hasLoad = false;
  float solar_kw = 0, load_kw = 0;
  float solar_v = 0, solar_a = 0, load_v = 0, load_a = 0;
};

unsigned long lastSend = 0, offlineSince = 0;
bool relayState[8] = {false};

void setupSensors() {
#if SENSOR_MODE == MODE_INA219
  Wire.begin(I2C_SDA, I2C_SCL);
  solarOk = inaSolar.begin(&Wire);
  inaSolar.setCalibration_32V_2A();
  #if HAVE_LOAD_INA219
    loadOk = inaLoad.begin(&Wire);
    inaLoad.setCalibration_32V_2A();
  #endif
  Serial.printf("INA219 solar: %s\n", solarOk ? "OK" : "NOT FOUND");
#endif
}

Measurements readMeasurements() {
  Measurements m;
#if SENSOR_MODE == MODE_TEST
  // Synthetic values - flagged as simulated in the payload. NOT real data.
  float t = millis() / 1000.0f;
  m.hasSolar = m.hasLoad = true;
  m.solar_kw = 0.60f + 0.40f * sinf(t / 40.0f);
  m.load_kw  = 0.35f + 0.15f * sinf(t / 17.0f + 1.0f);
  m.solar_v = 18.0f; m.solar_a = m.solar_kw * 1000.0f / 18.0f;
#else
  if (solarOk) {
    float v = inaSolar.getBusVoltage_V();
    float a = inaSolar.getCurrent_mA() / 1000.0f;
    if (a < 0) a = 0;                       // ignore reverse current noise
    m.hasSolar = true; m.solar_v = v; m.solar_a = a; m.solar_kw = v * a / 1000.0f;
  }
  #if HAVE_LOAD_INA219
  if (loadOk) {
    float v = inaLoad.getBusVoltage_V();
    float a = inaLoad.getCurrent_mA() / 1000.0f;
    if (a < 0) a = 0;
    m.hasLoad = true; m.load_v = v; m.load_a = a; m.load_kw = v * a / 1000.0f;
  }
  #endif
  // Using an AC meter (PZEM-004T etc.)? Read it here (UART2: RX=GPIO16, TX=GPIO17) and set m.hasLoad / m.load_kw.
#endif
  return m;
}

void relayWrite(size_t i, bool on) {
  relayState[i] = on;
  digitalWrite(RELAYS[i].pin, (on != RELAY_ACTIVE_LOW) ? HIGH : LOW);
}

void setupRelays() {
  for (size_t i = 0; RELAYS[i].id; i++) { pinMode(RELAYS[i].pin, OUTPUT); relayWrite(i, false); } // start OFF
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.setSleep(false);                     // keeps latency steady for regular posts
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) { delay(300); Serial.print("."); }
  Serial.println(WiFi.status() == WL_CONNECTED ? "\nConnected, IP: " + WiFi.localIP().toString() : "\nWi-Fi not connected yet (will keep retrying).");
}

void sendReading() {
  Measurements m = readMeasurements();

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["chip"] = ESP.getChipModel();         // e.g. "ESP32-D0WDQ6"
  doc["fw"] = FW_VERSION;
  doc["ip"] = WiFi.localIP().toString();
  doc["rssi"] = WiFi.RSSI();
  doc["uptime_s"] = millis() / 1000;
  doc["free_heap"] = ESP.getFreeHeap();
  doc["interval_ms"] = SEND_INTERVAL_MS;
#if SENSOR_MODE == MODE_TEST
  doc["source"] = "esp32-test";
  doc["simulated"] = true;                  // dashboard shows a TEST DATA badge
#else
  doc["source"] = "esp32";
  doc["sensors"]["solar"] = solarOk ? "ok" : "not found";
  #if HAVE_LOAD_INA219
  doc["sensors"]["load"] = loadOk ? "ok" : "not found";
  #endif
#endif
  if (m.hasSolar) { doc["solar_kw"] = m.solar_kw; doc["solar_v"] = m.solar_v; doc["solar_a"] = m.solar_a; }
  if (m.hasLoad)  { doc["load_kw"]  = m.load_kw;  doc["load_v"]  = m.load_v;  doc["load_a"]  = m.load_a; }
  // grid_import_kw / grid_export_kw: add them here ONLY if you have a grid-side meter;
  // otherwise the server derives them from load - solar and labels them "derived".
  // Per-room watts (optional):  doc["rooms"]["r1"] = watts;
  for (size_t i = 0; RELAYS[i].id; i++) doc["relays"][RELAYS[i].id] = relayState[i];

  if (!m.hasSolar && !m.hasLoad) { Serial.println("No sensor data; skipping send."); return; }

  String body; serializeJson(doc, body);
  WiFiClient client; HTTPClient http;
  http.setReuse(false);
  http.setTimeout(4000);
  if (!http.begin(client, SERVER_URL)) { Serial.println("http.begin failed"); return; }
  http.addHeader("Content-Type", "application/json");
  if (strlen(API_TOKEN) > 0) http.addHeader("X-SolarSure-Token", API_TOKEN);
  int code = http.POST(body);
  Serial.printf("POST %d  %s\n", code, body.c_str());
  if (code == 200 || code == 201) {
    digitalWrite(LED_BUILTIN, HIGH);        // LED flash = delivered (active HIGH on ESP32 boards)
    JsonDocument reply;
    if (!deserializeJson(reply, http.getString()) && reply["relays"].is<JsonObject>()) {
      for (size_t i = 0; RELAYS[i].id; i++)
        if (reply["relays"][RELAYS[i].id].is<bool>()) relayWrite(i, reply["relays"][RELAYS[i].id].as<bool>());
    }
    delay(30); digitalWrite(LED_BUILTIN, LOW);
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT); digitalWrite(LED_BUILTIN, LOW);
  setupRelays();
  setupSensors();
  connectWiFi();
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    offlineSince = 0;
    if (millis() - lastSend >= SEND_INTERVAL_MS) { lastSend = millis(); sendReading(); }
  } else {
    if (!offlineSince) offlineSince = millis();
    if (millis() - offlineSince > 300000UL) ESP.restart();   // Wi-Fi lost for 5 min -> reboot
    delay(500);
  }
  delay(1);
}
