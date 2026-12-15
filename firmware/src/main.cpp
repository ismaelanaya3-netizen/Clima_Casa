// main.cpp — Orquestación. Sin lógica de negocio: solo inicia los módulos y
// les da turno en el loop.
#include <Arduino.h>

#include "app_config.h"
#include "ble/ble_scanner.h"
#include "core/channels.h"
#include "net/time_sync.h"
#include "net/time_util.h"
#include "net/wifi_manager.h"
#include "rtd/rtd_manager.h"
#include "secrets_resolve.h"
#include "system/heap_monitor.h"
#include "system/log.h"
#include "system/reset_info.h"
#include "system/size_probe.h"
#include "system/status_led.h"
#include "system/watchdog.h"
#include "web/web_server.h"

namespace {

uint32_t g_last_status_ms = 0;
cc::Channels g_channels;

void logHeap(const char* stage) {
  const cc::heap::Stats s = cc::heap::stats();
  LOGI("heap", "tras %-8s libre %6lu  mín %6lu  bloque %6lu", stage,
       static_cast<unsigned long>(s.free_bytes), static_cast<unsigned long>(s.min_free_bytes),
       static_cast<unsigned long>(s.largest_block));
}

void updateLed() {
  using cc::led::Pattern;
  if (!cc::wifi::connected() && !cc::timesync::valid()) {
    cc::led::set(Pattern::NoWifi);
  } else if (!cc::timesync::valid()) {
    cc::led::set(Pattern::NoTime);
  } else {
    // Con hora válida el gateway ya puede registrar aunque se caiga el WiFi.
    cc::led::set(cc::wifi::connected() ? Pattern::Ok : Pattern::NoWifi);
  }
}

void logStatus() {
  const cc::heap::Stats h = cc::heap::stats();
  char ip[16];
  cc::wifi::ipString(ip, sizeof ip);
  char when[32] = "sin hora";
  if (const uint32_t t = cc::timesync::now()) {
    cc::timeutil::formatIso(when, sizeof when, t, cfg::kUtcOffsetS);
  }
  LOGI("sys", "up %lus | heap %lu (mín %lu, bloque %lu) | wifi %s %s %ddBm | %s",
       static_cast<unsigned long>(millis() / 1000), static_cast<unsigned long>(h.free_bytes),
       static_cast<unsigned long>(h.min_free_bytes),
       static_cast<unsigned long>(h.largest_block), cc::wifi::stateName(), ip,
       cc::wifi::rssi(), when);

  const cc::ble::Stats b = cc::ble::stats();
  LOGI("ble", "anuncios %lu | BTHome %lu: nuevos %lu, dup %lu, cifrados %lu, inválidos %lu, parciales %lu",
       static_cast<unsigned long>(b.adverts), static_cast<unsigned long>(b.bthome),
       static_cast<unsigned long>(b.packets), static_cast<unsigned long>(b.duplicates),
       static_cast<unsigned long>(b.encrypted), static_cast<unsigned long>(b.invalid),
       static_cast<unsigned long>(b.partial));
}

}  // namespace

void setup() {
  Serial.begin(115200);
  cc::reset_info::begin();
  cc::log::begin();
  cc::led::begin();

  LOGI("sys", "%s %s — reset: %s / %s, reinicios: %lu", FW_NAME, FW_VERSION,
       cc::reset_info::hwReason(), cc::reset_info::appReason(),
       static_cast<unsigned long>(cc::reset_info::bootCount()));
  if (cc::reset_info::wasUnexpected()) {
    LOGW("sys", "el reinicio anterior fue inesperado");
  }
#if CC_SECRETS_ARE_PLACEHOLDERS
  LOGW("sys", "sin include/secrets.h: credenciales de ejemplo, el WiFi no conectará");
#endif

  cc::watchdog::begin(cfg::kWdtTimeoutS);
  cc::watchdog::addCurrentTask();

  g_channels.loadDefaults();
  logHeap("arranque");

  cc::timesync::begin();
  cc::wifi::begin(SECRET_WIFI_SSID, SECRET_WIFI_PASS);
  logHeap("WiFi");

  cc::rtd::begin();

  cc::ble::begin();
  logHeap("NimBLE");

  cc::web::begin(&g_channels);
  logHeap("web");

  logStatus();
}

void loop() {
  const uint32_t now = millis();
  cc::watchdog::feed();

  cc::wifi::tick(now);
  cc::timesync::tick(now, cc::wifi::connected());
  cc::heap::tick(now);
  cc::ble::tick(now);
  cc::rtd::tick(now);

#if defined(CC_SIZE_PROBE) && CC_SIZE_PROBE
  cc::probe::tick(now, cc::wifi::connected(), cc::timesync::valid());
#endif

  updateLed();
  cc::led::tick(now);

  if (now - g_last_status_ms >= cfg::kStatusLogMs) {
    g_last_status_ms = now;
    logStatus();
  }

  delay(10);  // cede CPU a otras tareas del núcleo 1
}
