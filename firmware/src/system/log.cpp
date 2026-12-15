#include "log.h"

#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/semphr.h>
#include <stdarg.h>
#include <stdio.h>
#include <time.h>

#include "net/time_util.h"

namespace cc::log {

namespace {
LogRing g_ring;
SemaphoreHandle_t g_mutex = nullptr;
}  // namespace

void begin() {
  if (g_mutex == nullptr) g_mutex = xSemaphoreCreateMutex();
}

void write(LogLevel lvl, const char* tag, const char* fmt, ...) {
  // Formatear fuera del mutex para no retener a otras tareas.
  char body[cfg::kLogMsgLen];
  int n = snprintf(body, sizeof body, "[%s] ", tag ? tag : "-");
  if (n < 0) n = 0;
  if (static_cast<size_t>(n) < sizeof body) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(body + n, sizeof body - n, fmt, ap);
    va_end(ap);
  }

  const uint32_t up = millis() / 1000;
  const time_t now = time(nullptr);
  const uint32_t epoch =
      timeutil::isValidEpoch(static_cast<uint32_t>(now)) ? static_cast<uint32_t>(now) : 0;

  if (g_mutex) xSemaphoreTake(g_mutex, portMAX_DELAY);
  g_ring.push(up, epoch, lvl, body);
  if (epoch) {
    const timeutil::Civil c = timeutil::toCivil(epoch, cfg::kUtcOffsetS);
    Serial.printf("%02u:%02u:%02u %s %s\n", c.hour, c.minute, c.second, logLevelName(lvl),
                  body);
  } else {
    Serial.printf("+%lus %s %s\n", static_cast<unsigned long>(up), logLevelName(lvl), body);
  }
  if (g_mutex) xSemaphoreGive(g_mutex);
}

size_t snapshot(LogEntry* out, size_t max) {
  if (out == nullptr || max == 0) return 0;
  if (g_mutex) xSemaphoreTake(g_mutex, portMAX_DELAY);
  const size_t sz = g_ring.size();
  const size_t first = sz > max ? sz - max : 0;  // si no caben, los más recientes
  size_t k = 0;
  for (size_t i = first; i < sz; ++i) out[k++] = g_ring.at(i);
  if (g_mutex) xSemaphoreGive(g_mutex);
  return k;
}

uint32_t total() { return g_ring.total(); }

}  // namespace cc::log
