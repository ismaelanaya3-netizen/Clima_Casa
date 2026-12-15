// reset_info.h — Motivo del último reinicio y reinicio controlado.
//
// Combina el motivo de hardware (esp_reset_reason) con un motivo propio de la
// aplicación guardado en RTC RAM sin inicializar, que sobrevive a un reinicio
// por software pero no a un corte de energía.
#pragma once

#include <stdint.h>

namespace cc::reset_info {

enum class AppReason : uint32_t {
  None = 0,
  HeapLow = 1,      // heap por debajo del umbral crítico
  ConfigChange = 2, // cambio de configuración que exige reiniciar
  Ota = 3,          // actualización de firmware
  UserRequest = 4,  // pedido explícito (API / botón)
};

// Leer y limpiar el motivo guardado. Llamar al inicio de setup().
void begin();

const char* hwReason();    // "power_on", "sw", "panic", "task_wdt", "brownout", …
const char* appReason();   // "none", "heap_low", …
uint32_t bootCount();      // reinicios desde el último encendido (0 = recién encendido)

// true si el reinicio fue anómalo (pánico, watchdog, brownout…), para alertar.
bool wasUnexpected();

// Guarda el motivo, deja un log y reinicia. No retorna.
[[noreturn]] void restart(AppReason why);

}  // namespace cc::reset_info
