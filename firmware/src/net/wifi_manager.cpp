#include "wifi_manager.h"

#include <WiFi.h>

#include "app_config.h"
#include "system/log.h"

namespace cc::wifi {

namespace {

const char* g_ssid = nullptr;
const char* g_pass = nullptr;

State g_state = State::Idle;
uint32_t g_state_since_ms = 0;
uint32_t g_backoff_ms = cfg::kWifiBackoffMinMs;
uint32_t g_connects = 0;
uint32_t g_connected_since_ms = 0;

// Banderas escritas desde la tarea de eventos WiFi y leídas en el loop.
volatile bool g_ev_got_ip = false;
volatile bool g_ev_disconnected = false;
volatile uint8_t g_ev_reason = 0;

void onEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  switch (event) {
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
      g_ev_got_ip = true;
      break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
      g_ev_reason = info.wifi_sta_disconnected.reason;
      g_ev_disconnected = true;
      break;
    default:
      break;
  }
}

void enter(State s, uint32_t now_ms) {
  g_state = s;
  g_state_since_ms = now_ms;
}

void startAttempt(uint32_t now_ms) {
  g_ev_got_ip = false;
  g_ev_disconnected = false;
  WiFi.begin(g_ssid, g_pass);
  enter(State::Connecting, now_ms);
  // Se muestra el largo para detectar espacios al final del SSID.
  LOGI("wifi", "conectando a \"%s\" (%u caracteres)…", g_ssid,
       static_cast<unsigned>(strlen(g_ssid)));
}

void scheduleRetry(uint32_t now_ms) {
  WiFi.disconnect(false, false);
  enter(State::Backoff, now_ms);
  LOGW("wifi", "reintento en %lu s", static_cast<unsigned long>(g_backoff_ms / 1000));
}

void growBackoff() {
  g_backoff_ms = g_backoff_ms * 2;
  if (g_backoff_ms > cfg::kWifiBackoffMaxMs) g_backoff_ms = cfg::kWifiBackoffMaxMs;
}

}  // namespace

void begin(const char* ssid, const char* pass) {
  g_ssid = ssid;
  g_pass = pass;

  WiFi.persistent(false);         // no escribir credenciales en NVS
  WiFi.setHostname(cfg::kHostname);  // antes de mode()
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);   // la reconexión la maneja este módulo
  WiFi.setSleep(true);            // obligatorio con BLE activo
  WiFi.onEvent(onEvent);

  startAttempt(millis());
}

void tick(uint32_t now_ms) {
  switch (g_state) {
    case State::Idle:
      break;

    case State::Connecting:
      if (g_ev_got_ip) {
        g_ev_got_ip = false;
        if (g_connects > 0) LOGI("wifi", "reconectado");
        ++g_connects;
        g_backoff_ms = cfg::kWifiBackoffMinMs;
        g_connected_since_ms = now_ms;
        enter(State::Connected, now_ms);
        char ip[16];
        ipString(ip, sizeof ip);
        LOGI("wifi", "conectado: IP %s, RSSI %d dBm, canal %d", ip, WiFi.RSSI(),
             WiFi.channel());
      } else if (now_ms - g_state_since_ms >= cfg::kWifiConnectTimeoutMs) {
        LOGW("wifi", "sin conexión tras %lu s (motivo %u)",
             static_cast<unsigned long>(cfg::kWifiConnectTimeoutMs / 1000), g_ev_reason);
        scheduleRetry(now_ms);
        growBackoff();
      }
      break;

    case State::Connected:
      if (g_ev_disconnected) {
        g_ev_disconnected = false;
        g_connected_since_ms = 0;
        LOGW("wifi", "desconectado (motivo %u)", g_ev_reason);
        // Primer reintento con el backoff mínimo.
        g_backoff_ms = cfg::kWifiBackoffMinMs;
        scheduleRetry(now_ms);
      }
      break;

    case State::Backoff:
      if (now_ms - g_state_since_ms >= g_backoff_ms) startAttempt(now_ms);
      break;
  }
}

bool connected() { return g_state == State::Connected; }

State state() { return g_state; }

const char* stateName() {
  switch (g_state) {
    case State::Idle:       return "idle";
    case State::Connecting: return "connecting";
    case State::Connected:  return "connected";
    case State::Backoff:    return "backoff";
  }
  return "?";
}

int8_t rssi() { return connected() ? static_cast<int8_t>(WiFi.RSSI()) : 0; }

uint32_t reconnects() { return g_connects > 0 ? g_connects - 1 : 0; }

uint32_t connectedSinceMs() { return g_connected_since_ms; }

void ipString(char* out, uint8_t len) {
  if (out == nullptr || len == 0) return;
  if (!connected()) {
    snprintf(out, len, "-");
    return;
  }
  const IPAddress ip = WiFi.localIP();
  snprintf(out, len, "%u.%u.%u.%u", ip[0], ip[1], ip[2], ip[3]);
}

}  // namespace cc::wifi
