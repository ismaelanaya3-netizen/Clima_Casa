#include "api_latest.h"

#include <ArduinoJson.h>

namespace cc::web {

namespace {

// °C×100 → número con 2 decimales; %×100 → 1 decimal.
double tempC(int16_t c100) { return c100 / 100.0; }
double humP(uint16_t p100) { return static_cast<int32_t>((p100 + 5) / 10) / 10.0; }

}  // namespace

void writeLatestJson(const LatestView& v, uint32_t ts, uint32_t uptime_s, Print& out) {
  JsonDocument doc;
  doc["v"] = 1;
  if (ts) doc["ts"] = ts; else doc["ts"] = nullptr;
  doc["uptime_s"] = uptime_s;

  JsonArray chans = doc["channels"].to<JsonArray>();
  JsonObject deltas = doc["delta_ext"].to<JsonObject>();
  for (size_t i = 0; i < v.n_ch; ++i) {
    const LatestChannel& c = v.ch[i];
    JsonObject o = chans.add<JsonObject>();
    o["id"] = c.id;
    o["name"] = c.name;
    if (c.has_t) o["t"] = tempC(c.t_c100); else o["t"] = nullptr;
    if (c.has_h) o["h"] = humP(c.h_p100); else o["h"] = nullptr;
    if (c.has_bat) o["bat"] = c.bat; else o["bat"] = nullptr;
    if (c.has_rssi) o["rssi"] = c.rssi; else o["rssi"] = nullptr;
    if (c.has_age) o["age_s"] = c.age_s; else o["age_s"] = nullptr;
    o["ok"] = c.ok;

    int16_t d;
    if (deltaExt(v, i, d)) deltas[c.id] = tempC(d);
  }

  JsonArray un = doc["unassigned"].to<JsonArray>();
  for (size_t i = 0; i < v.n_un; ++i) {
    const LatestUnassigned& u = v.un[i];
    JsonObject o = un.add<JsonObject>();
    char mac[18];
    u.mac.format(mac, sizeof mac);
    o["mac"] = mac;  // se copia (char* no constante)
    if (u.has_t) o["t"] = tempC(u.t_c100); else o["t"] = nullptr;
    if (u.has_h) o["h"] = humP(u.h_p100); else o["h"] = nullptr;
    if (u.has_bat) o["bat"] = u.bat; else o["bat"] = nullptr;
    o["rssi"] = u.rssi;
    o["age_s"] = u.age_s;
  }

  serializeJson(doc, out);
}

}  // namespace cc::web
