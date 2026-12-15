#include "reset_info.h"

#include <Arduino.h>
#include <esp_attr.h>
#include <esp_system.h>

#include "log.h"

namespace cc::reset_info {

namespace {

constexpr uint32_t kMagic = 0xC11A0CA5;

// RTC RAM sin inicializar: conserva su valor en reinicios por software.
struct Persist {
  uint32_t magic;
  uint32_t app_reason;
  uint32_t boot_count;
};
RTC_NOINIT_ATTR Persist g_persist;

esp_reset_reason_t g_hw = ESP_RST_UNKNOWN;
AppReason g_app = AppReason::None;

}  // namespace

void begin() {
  g_hw = esp_reset_reason();
  const bool power_cycle = (g_hw == ESP_RST_POWERON || g_hw == ESP_RST_BROWNOUT);

  if (g_persist.magic != kMagic || power_cycle) {
    g_persist.magic = kMagic;
    g_persist.boot_count = 0;
    g_app = AppReason::None;
  } else {
    g_persist.boot_count++;
    g_app = static_cast<AppReason>(g_persist.app_reason);
  }
  g_persist.app_reason = static_cast<uint32_t>(AppReason::None);
}

const char* hwReason() {
  switch (g_hw) {
    case ESP_RST_POWERON:   return "power_on";
    case ESP_RST_EXT:       return "ext_pin";
    case ESP_RST_SW:        return "sw";
    case ESP_RST_PANIC:     return "panic";
    case ESP_RST_INT_WDT:   return "int_wdt";
    case ESP_RST_TASK_WDT:  return "task_wdt";
    case ESP_RST_WDT:       return "other_wdt";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT:  return "brownout";
    case ESP_RST_SDIO:      return "sdio";
    default:                return "unknown";
  }
}

const char* appReason() {
  switch (g_app) {
    case AppReason::None:         return "none";
    case AppReason::HeapLow:      return "heap_low";
    case AppReason::ConfigChange: return "config_change";
    case AppReason::Ota:          return "ota";
    case AppReason::UserRequest:  return "user_request";
  }
  return "unknown";
}

uint32_t bootCount() { return g_persist.boot_count; }

bool wasUnexpected() {
  switch (g_hw) {
    case ESP_RST_PANIC:
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
    case ESP_RST_BROWNOUT:
      return true;
    case ESP_RST_SW:
      return g_app == AppReason::HeapLow;
    default:
      return false;
  }
}

void restart(AppReason why) {
  g_persist.magic = kMagic;
  g_persist.app_reason = static_cast<uint32_t>(why);
  g_app = why;
  LOGW("sys", "reinicio controlado: %s", appReason());
  Serial.flush();
  delay(200);
  esp_restart();
  while (true) {
  }
}

}  // namespace cc::reset_info
