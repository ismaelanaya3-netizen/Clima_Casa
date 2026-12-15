// Solo se compila en el entorno esp32_probe (ver build_src_filter).
#include "size_probe.h"

#if defined(CC_SIZE_PROBE) && CC_SIZE_PROBE

#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESPAsyncWebServer.h>
#include <HTTPClient.h>
#include <NimBLEDevice.h>
#include <WiFiClientSecure.h>

#include "app_config.h"
#include "system/heap_monitor.h"
#include "system/log.h"

namespace cc::probe {

namespace {

constexpr uint32_t kBleReportMs = 30000;
constexpr uint32_t kTlsEveryMs = 10UL * 60UL * 1000UL;
constexpr const char* kTlsUrl = "https://www.google.com/generate_204";

AsyncWebServer g_server(80);
NimBLEScan* g_scan = nullptr;

// Contadores escritos desde la tarea del host NimBLE.
portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;
uint32_t g_adv_total = 0;
uint32_t g_adv_bthome = 0;
char g_last_bthome_mac[18] = "-";
int g_last_bthome_rssi = 0;

uint32_t g_last_ble_report_ms = 0;
uint32_t g_last_tls_ms = 0;
bool g_tls_done_once = false;

void logHeap(const char* stage) {
  const heap::Stats s = heap::stats();
  LOGI("probe", "heap tras %-12s libre %6lu  mín %6lu  bloque %6lu", stage,
       static_cast<unsigned long>(s.free_bytes), static_cast<unsigned long>(s.min_free_bytes),
       static_cast<unsigned long>(s.largest_block));
}

class ScanCb : public NimBLEScanCallbacks {
  void onResult(const NimBLEAdvertisedDevice* dev) override {
    const bool bthome = dev->haveServiceData() &&
                        !dev->getServiceData(NimBLEUUID(static_cast<uint16_t>(0xFCD2))).empty();
    portENTER_CRITICAL(&g_mux);
    ++g_adv_total;
    if (bthome) {
      ++g_adv_bthome;
      g_last_bthome_rssi = dev->getRSSI();
      strncpy(g_last_bthome_mac, dev->getAddress().toString().c_str(),
              sizeof(g_last_bthome_mac) - 1);
    }
    portEXIT_CRITICAL(&g_mux);
  }
};
ScanCb g_scan_cb;

void startScan() {
  if (g_scan) g_scan->start(0, false, true);  // 0 = continuo
}

void stopScan() {
  if (g_scan && g_scan->isScanning()) g_scan->stop();
}

void tlsTest() {
  stopScan();  // misma estrategia que tendrán sync/ y alerts/
  logHeap("pausa BLE");
  const uint32_t min_before = heap::stats().min_free_bytes;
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
  const uint32_t min_after = heap::stats().min_free_bytes;
  LOGI("probe", "TLS GET %s → %d en %lu ms; mín heap %lu → %lu", kTlsUrl, code,
       static_cast<unsigned long>(dt), static_cast<unsigned long>(min_before),
       static_cast<unsigned long>(min_after));
  logHeap("TLS");
  startScan();
}

}  // namespace

void begin() {
  logHeap("arranque");

  NimBLEDevice::init("");
  logHeap("NimBLE init");

  g_scan = NimBLEDevice::getScan();
  g_scan->setScanCallbacks(&g_scan_cb, true);  // true = recibir duplicados
  g_scan->setActiveScan(false);                // pasivo
  g_scan->setInterval(100);                    // ms
  g_scan->setWindow(30);                       // ms: deja aire a WiFi
  g_scan->setMaxResults(0);                    // no guardar resultados
  startScan();
  logHeap("escaneo BLE");

  g_server.on("/probe", HTTP_GET, [](AsyncWebServerRequest* req) {
    const heap::Stats s = heap::stats();
    JsonDocument doc;
    doc["fw"] = FW_VERSION;
    doc["heap_free"] = s.free_bytes;
    doc["heap_min"] = s.min_free_bytes;
    doc["heap_block"] = s.largest_block;
    portENTER_CRITICAL(&g_mux);
    doc["adv_total"] = g_adv_total;
    doc["adv_bthome"] = g_adv_bthome;
    portEXIT_CRITICAL(&g_mux);
    String out;
    serializeJson(doc, out);
    req->send(200, "application/json", out);
  });
  g_server.begin();
  logHeap("servidor web");
}

void tick(uint32_t now_ms, bool wifi_connected, bool time_valid) {
  if (now_ms - g_last_ble_report_ms >= kBleReportMs) {
    g_last_ble_report_ms = now_ms;
    uint32_t total, bthome;
    char mac[18];
    int rssi;
    portENTER_CRITICAL(&g_mux);
    total = g_adv_total;
    bthome = g_adv_bthome;
    memcpy(mac, g_last_bthome_mac, sizeof mac);
    rssi = g_last_bthome_rssi;
    portEXIT_CRITICAL(&g_mux);
    LOGI("probe", "BLE: %lu anuncios, %lu BTHome (último %s, %d dBm)",
         static_cast<unsigned long>(total), static_cast<unsigned long>(bthome), mac, rssi);
  }

  // TLS solo con WiFi y hora válida (la validación de certificados la necesitará).
  if (wifi_connected && time_valid &&
      (!g_tls_done_once || now_ms - g_last_tls_ms >= kTlsEveryMs)) {
    g_tls_done_once = true;
    g_last_tls_ms = now_ms;
    tlsTest();
  }
}

}  // namespace cc::probe

#endif  // CC_SIZE_PROBE
