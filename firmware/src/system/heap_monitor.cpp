#include "heap_monitor.h"

#include <esp_heap_caps.h>

#include "app_config.h"
#include "log.h"
#include "reset_info.h"

namespace cc::heap {

namespace {
uint32_t g_last_check_ms = 0;
uint32_t g_last_warn_ms = 0;
uint8_t g_critical_streak = 0;
bool g_warned_once = false;
constexpr uint32_t kWarnEveryMs = 5UL * 60UL * 1000UL;
}  // namespace

Stats stats() {
  Stats s;
  s.free_bytes = heap_caps_get_free_size(MALLOC_CAP_8BIT);
  s.min_free_bytes = heap_caps_get_minimum_free_size(MALLOC_CAP_8BIT);
  s.largest_block = heap_caps_get_largest_free_block(MALLOC_CAP_8BIT);
  return s;
}

void tick(uint32_t now_ms) {
  if (now_ms - g_last_check_ms < cfg::kHeapCheckMs) return;
  g_last_check_ms = now_ms;

  const Stats s = stats();

  if (s.free_bytes < cfg::kHeapCriticalBytes) {
    ++g_critical_streak;
    LOGE("heap", "crítico: libre %lu B (%u/%u)", static_cast<unsigned long>(s.free_bytes),
         g_critical_streak, cfg::kHeapCriticalChecks);
    if (g_critical_streak >= cfg::kHeapCriticalChecks) {
      reset_info::restart(reset_info::AppReason::HeapLow);
    }
    return;
  }
  g_critical_streak = 0;

  if (s.free_bytes < cfg::kHeapWarnBytes &&
      (!g_warned_once || now_ms - g_last_warn_ms >= kWarnEveryMs)) {
    g_warned_once = true;
    g_last_warn_ms = now_ms;
    LOGW("heap", "bajo: libre %lu B, mín %lu B, bloque %lu B",
         static_cast<unsigned long>(s.free_bytes), static_cast<unsigned long>(s.min_free_bytes),
         static_cast<unsigned long>(s.largest_block));
  }
}

}  // namespace cc::heap
