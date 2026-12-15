#include "watchdog.h"

#include <esp_idf_version.h>
#include <esp_task_wdt.h>

#include "log.h"

namespace cc::watchdog {

void begin(uint32_t timeout_s) {
#if ESP_IDF_VERSION_MAJOR >= 5
  // Arduino-ESP32 3.x (IDF 5): el TWDT ya puede estar iniciado → reconfigurar.
  esp_task_wdt_config_t c = {};
  c.timeout_ms = timeout_s * 1000;
  c.idle_core_mask = (1 << 0);  // vigila la tarea idle del núcleo 0 (WiFi/BLE)
  c.trigger_panic = true;
  esp_err_t err = esp_task_wdt_init(&c);
  if (err == ESP_ERR_INVALID_STATE) err = esp_task_wdt_reconfigure(&c);
#else
  // Arduino-ESP32 2.x (IDF 4.4): si ya estaba iniciado, init lo reconfigura.
  esp_err_t err = esp_task_wdt_init(timeout_s, true);
#endif
  if (err != ESP_OK) {
    LOGE("wdt", "no se pudo iniciar el watchdog (%d)", static_cast<int>(err));
  } else {
    LOGI("wdt", "watchdog de tareas: %lu s", static_cast<unsigned long>(timeout_s));
  }
}

void addCurrentTask() {
  const esp_err_t err = esp_task_wdt_add(nullptr);
  if (err != ESP_OK && err != ESP_ERR_INVALID_ARG) {  // INVALID_ARG = ya suscrita
    LOGE("wdt", "no se pudo suscribir la tarea (%d)", static_cast<int>(err));
  }
}

void removeCurrentTask() { esp_task_wdt_delete(nullptr); }

void feed() { esp_task_wdt_reset(); }

}  // namespace cc::watchdog
