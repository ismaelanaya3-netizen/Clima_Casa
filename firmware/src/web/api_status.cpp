#include "api_status.h"

#include <Arduino.h>
#include <ArduinoJson.h>

#include "app_config.h"
#include "ble/ble_scanner.h"
#include "net/time_sync.h"
#include "net/wifi_manager.h"
#include "rtd/rtd_manager.h"
#include "system/heap_monitor.h"
#include "system/log.h"
#include "system/reset_info.h"

namespace cc::web {

namespace {

// Estáticos: los handlers corren uno a la vez en la tarea async_tcp.
SensorTable g_sensors;
LogEntry g_events[cfg::kLogRingEntries];

double round2(float v) { return lroundf(v * 100.0f) / 100.0; }

void addSystem(JsonDocument& doc) {
  doc["fw"] = FW_VERSION;
  doc["uptime_s"] = millis() / 1000;

  JsonObject reset = doc["reset"].to<JsonObject>();
  reset["hw"] = reset_info::hwReason();
  reset["app"] = reset_info::appReason();
  reset["boots"] = reset_info::bootCount();
  reset["unexpected"] = reset_info::wasUnexpected();

  const heap::Stats h = heap::stats();
  JsonObject heap = doc["heap"].to<JsonObject>();
  heap["free"] = h.free_bytes;
  heap["min"] = h.min_free_bytes;
  heap["largest"] = h.largest_block;
}

void addNetwork(JsonDocument& doc) {
  JsonObject w = doc["wifi"].to<JsonObject>();
  w["state"] = wifi::stateName();
  char ip[16];
  wifi::ipString(ip, sizeof ip);
  w["ip"] = ip;
  w["rssi"] = wifi::rssi();
  w["reconnects"] = wifi::reconnects();

  JsonObject t = doc["time"].to<JsonObject>();
  t["valid"] = timesync::valid();
  if (const uint32_t now = timesync::now()) t["now"] = now; else t["now"] = nullptr;
  if (const uint32_t ls = timesync::lastSyncEpoch()) t["last_sync"] = ls;
  else t["last_sync"] = nullptr;
  t["syncs"] = timesync::syncCount();
}

void addBle(JsonDocument& doc, const Channels& channels, uint32_t now_ms) {
  const ble::Stats s = ble::stats();
  JsonObject b = doc["ble"].to<JsonObject>();
  b["scanning"] = ble::scanning();
  b["adverts"] = s.adverts;
  b["bthome"] = s.bthome;
  b["packets"] = s.packets;
  b["duplicates"] = s.duplicates;
  b["encrypted"] = s.encrypted;
  b["invalid"] = s.invalid;
  b["partial"] = s.partial;

  ble::copyTable(g_sensors);
  JsonArray arr = doc["sensors"].to<JsonArray>();
  for (size_t i = 0; i < g_sensors.size(); ++i) {
    const SensorState& st = g_sensors.at(i);
    JsonObject o = arr.add<JsonObject>();
    char mac[18];
    st.mac.format(mac, sizeof mac);
    o["mac"] = mac;
    const int ch = channels.indexOfMac(st.mac);
    if (ch >= 0) o["channel"] = channels.at(ch).id; else o["channel"] = nullptr;
    o["rssi"] = st.rssi;
    o["last_rx_s"] = (now_ms - st.last_rx_ms) / 1000;
    o["packets"] = st.packets;
    o["adverts"] = st.adverts;
    if (st.has_battery) o["bat"] = st.battery_pct; else o["bat"] = nullptr;
    if (st.has_voltage) o["voltage"] = st.voltage_mv / 1000.0; else o["voltage"] = nullptr;
  }
}

void addRtd(JsonDocument& doc, const Channels& channels) {
  JsonArray arr = doc["rtd"].to<JsonArray>();
  for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) {
    const rtd::ChannelStatus s = rtd::status(i);
    JsonObject o = arr.add<JsonObject>();
    const char* id = nullptr;
    for (size_t c = 0; c < channels.size(); ++c) {
      if (channels.at(c).kind == ChannelKind::Rtd && channels.at(c).rtd_index == i) {
        id = channels.at(c).id;
      }
    }
    o["id"] = id;
    o["health"] = rtd::healthName(s.health);
    if (s.health == rtd::Health::NotStarted || s.health == rtd::Health::SpiError) {
      o["t"] = nullptr;
      o["r"] = nullptr;
    } else {
      // Se muestran también las lecturas inválidas, para diagnosticar.
      o["t"] = round2(s.temp_c);
      o["r"] = round2(s.ohms);
    }
    o["raw"] = s.raw;
    o["fault"] = s.fault;
    o["config"] = s.config_read;
    o["reads"] = s.reads;
    o["faults"] = s.faults;
    o["spi_errors"] = s.spi_errors;
    o["out_of_range"] = s.out_of_range;
  }
}

void addEvents(JsonDocument& doc) {
  const size_t n = log::snapshot(g_events, cfg::kLogRingEntries);
  JsonArray arr = doc["events"].to<JsonArray>();
  for (size_t i = 0; i < n; ++i) {
    JsonObject o = arr.add<JsonObject>();
    o["up"] = g_events[i].uptime_s;
    o["ts"] = g_events[i].epoch;
    o["lvl"] = logLevelName(g_events[i].level);
    o["msg"] = static_cast<const char*>(g_events[i].msg);
  }
}

}  // namespace

void writeStatusJson(const Channels& channels, Print& out) {
  const uint32_t now_ms = millis();
  JsonDocument doc;
  addSystem(doc);
  addNetwork(doc);
  addBle(doc, channels, now_ms);
  addRtd(doc, channels);
  addEvents(doc);
  serializeJson(doc, out);
}

}  // namespace cc::web
