#include "time_sync.h"

#include <Arduino.h>
#include <esp_sntp.h>
#include <sys/time.h>
#include <time.h>

#include "app_config.h"
#include "net/time_util.h"
#include "system/log.h"

namespace cc::timesync {

namespace {

bool g_started = false;
// Escritas desde la tarea de lwIP (callback de SNTP), leídas en el loop.
volatile uint32_t g_last_sync_epoch = 0;
volatile uint32_t g_sync_count = 0;
uint32_t g_reported_count = 0;

void onSync(struct timeval* tv) {
  g_last_sync_epoch = static_cast<uint32_t>(tv->tv_sec);
  g_sync_count = g_sync_count + 1;
}

}  // namespace

void begin() {
  // La zona horaria se fija desde ya para que los logs locales sean correctos
  // en cuanto llegue la hora.
  setenv("TZ", cfg::kTimezone, 1);
  tzset();
}

void tick(uint32_t /*now_ms*/, bool wifi_connected) {
  if (!g_started && wifi_connected) {
    g_started = true;
    sntp_set_sync_interval(cfg::kNtpResyncMs);
    sntp_set_time_sync_notification_cb(onSync);
    configTzTime(cfg::kTimezone, cfg::kNtpServer1, cfg::kNtpServer2, cfg::kNtpServer3);
    LOGI("ntp", "SNTP iniciado (resync cada %lu h)",
         static_cast<unsigned long>(cfg::kNtpResyncMs / 3600000UL));
  }

  // Reportar cada sincronización desde el loop (no desde el callback).
  const uint32_t count = g_sync_count;
  if (count != g_reported_count) {
    g_reported_count = count;
    char iso[32];
    timeutil::formatIso(iso, sizeof iso, g_last_sync_epoch, cfg::kUtcOffsetS);
    LOGI("ntp", "hora sincronizada: %s (#%lu)", iso, static_cast<unsigned long>(count));
  }
}

bool valid() { return timeutil::isValidEpoch(static_cast<uint32_t>(time(nullptr))); }

uint32_t now() {
  const uint32_t t = static_cast<uint32_t>(time(nullptr));
  return timeutil::isValidEpoch(t) ? t : 0;
}

uint32_t lastSyncEpoch() { return g_last_sync_epoch; }

uint32_t syncCount() { return g_sync_count; }

}  // namespace cc::timesync
