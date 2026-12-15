#include "ble_scanner.h"

#include <Arduino.h>
#include <NimBLEDevice.h>

#include "app_config.h"
#include "ble/adv_parse.h"
#include "ble/bthome_parser.h"
#include "system/log.h"

namespace cc::ble {

namespace {

NimBLEScan* g_scan = nullptr;
bool g_paused = false;
uint32_t g_last_check_ms = 0;
uint32_t g_restarts = 0;
constexpr uint32_t kCheckEveryMs = 10000;

// La tabla y las estadísticas se tocan desde la tarea de NimBLE (callback) y
// desde otras tareas (web, loop). Las secciones críticas son cortas: sin logs
// ni reservas de memoria dentro.
portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;
SensorTable g_table;
Stats g_stats = {};

class ScanCallbacks : public NimBLEScanCallbacks {
  void onResult(const NimBLEAdvertisedDevice* dev) override {
    const std::vector<uint8_t>& payload = dev->getPayload();
    const uint8_t* sd = nullptr;
    size_t sd_len = 0;
    const bool is_bthome = adv::findServiceData16(payload.data(), payload.size(),
                                                  bthome::kServiceUuid, &sd, &sd_len);
    if (!is_bthome) {
      portENTER_CRITICAL(&g_mux);
      ++g_stats.adverts;
      portEXIT_CRITICAL(&g_mux);
      return;
    }

    bthome::Reading r;
    const bthome::Status st = bthome::parse(sd, sd_len, r);
    const MacAddr mac = MacAddr::fromLittleEndian(dev->getAddress().getVal());
    const int8_t rssi = static_cast<int8_t>(dev->getRSSI());
    const uint32_t now = millis();

    portENTER_CRITICAL(&g_mux);
    ++g_stats.adverts;
    ++g_stats.bthome;
    if (st == bthome::Status::Encrypted) {
      ++g_stats.encrypted;
    } else if (!bthome::usable(st)) {
      ++g_stats.invalid;
    } else {
      if (st != bthome::Status::Ok) ++g_stats.partial;
      if (g_table.update(mac, rssi, r, now)) {
        ++g_stats.packets;
      } else {
        ++g_stats.duplicates;
      }
    }
    portEXIT_CRITICAL(&g_mux);
  }

  void onScanEnd(const NimBLEScanResults&, int reason) override {
    // Con duración 0 el escaneo no debería terminar; si termina sin pausa
    // pedida (p. ej. por un error del controlador), se reanuda desde el loop.
    (void)reason;
  }
};
ScanCallbacks g_callbacks;

bool startScan() { return g_scan != nullptr && g_scan->start(0, false, true); }

}  // namespace

void begin() {
  NimBLEDevice::init("");
  g_scan = NimBLEDevice::getScan();
  g_scan->setScanCallbacks(&g_callbacks, true);  // true: recibir cada anuncio
  g_scan->setActiveScan(false);                  // pasivo: no pide scan response
  g_scan->setInterval(cfg::kBleScanIntervalMs);
  g_scan->setWindow(cfg::kBleScanWindowMs);
  g_scan->setDuplicateFilter(0);                 // sin filtro en el controlador
  g_scan->setMaxResults(0);                      // no acumular dispositivos
  g_paused = false;
  if (startScan()) {
    LOGI("ble", "escaneo pasivo %u/%u ms iniciado", cfg::kBleScanWindowMs,
         cfg::kBleScanIntervalMs);
  } else {
    LOGE("ble", "no se pudo iniciar el escaneo");
  }
}

void tick(uint32_t now_ms) {
  if (now_ms - g_last_check_ms < kCheckEveryMs) return;
  g_last_check_ms = now_ms;
  if (!g_paused && g_scan != nullptr && !g_scan->isScanning()) {
    ++g_restarts;
    LOGW("ble", "el escaneo se detuvo; reiniciando (#%lu)", static_cast<unsigned long>(g_restarts));
    startScan();
  }
}

void pause() {
  g_paused = true;
  if (g_scan != nullptr && g_scan->isScanning()) g_scan->stop();
  LOGD("ble", "escaneo en pausa");
}

void resume() {
  g_paused = false;
  if (!scanning() && !startScan()) LOGE("ble", "no se pudo reanudar el escaneo");
  LOGD("ble", "escaneo reanudado");
}

bool scanning() { return g_scan != nullptr && g_scan->isScanning(); }

void copyTable(SensorTable& out) {
  portENTER_CRITICAL(&g_mux);
  out = g_table;
  portEXIT_CRITICAL(&g_mux);
}

Stats stats() {
  portENTER_CRITICAL(&g_mux);
  const Stats s = g_stats;
  portEXIT_CRITICAL(&g_mux);
  return s;
}

}  // namespace cc::ble
