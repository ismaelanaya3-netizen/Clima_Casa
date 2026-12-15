// Solo se compila en el entorno esp32_probe (ver build_src_filter).
#include "size_probe.h"

#if defined(CC_SIZE_PROBE) && CC_SIZE_PROBE

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>

#include "ble/ble_scanner.h"
#include "system/heap_monitor.h"
#include "system/log.h"

namespace cc::probe {

namespace {

constexpr uint32_t kTlsEveryMs = 10UL * 60UL * 1000UL;
constexpr const char* kTlsUrl = "https://www.google.com/generate_204";

uint32_t g_last_tls_ms = 0;
bool g_done_once = false;

void tlsTest() {
  ble::pause();  // misma estrategia que tendrán sync/ y alerts/
  const heap::Stats before = heap::stats();
  const uint32_t t0 = millis();
  int code = -1;
  {
    WiFiClientSecure client;
    client.setInsecure();  // solo para medir; el firmware real valida el certificado
    HTTPClient http;
    http.setTimeout(10000);
    if (http.begin(client, kTlsUrl)) {
      code = http.GET();
      http.end();
    }
  }
  const uint32_t dt = millis() - t0;
  const heap::Stats after = heap::stats();
  ble::resume();
  LOGI("probe", "TLS GET → %d en %lu ms | libre antes %lu | mín histórico %lu → %lu", code,
       static_cast<unsigned long>(dt), static_cast<unsigned long>(before.free_bytes),
       static_cast<unsigned long>(before.min_free_bytes),
       static_cast<unsigned long>(after.min_free_bytes));
}

}  // namespace

void tick(uint32_t now_ms, bool wifi_connected, bool time_valid) {
  // TLS solo con WiFi y hora válida (validar certificados la necesitará).
  if (wifi_connected && time_valid && (!g_done_once || now_ms - g_last_tls_ms >= kTlsEveryMs)) {
    g_done_once = true;
    g_last_tls_ms = now_ms;
    tlsTest();
  }
}

}  // namespace cc::probe

#endif  // CC_SIZE_PROBE
