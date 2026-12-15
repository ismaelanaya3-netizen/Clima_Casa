// status_led.h — LED de estado (GPIO15) con patrones sin bloquear.
//
//   Booting  parpadeo rápido (100/100 ms)
//   NoWifi   parpadeo lento (500/500 ms)
//   NoTime   doble destello cada 2 s (WiFi OK, esperando NTP)
//   Ok       destello corto cada 3 s (latido)
//   Error    encendido fijo
#pragma once

#include <stdint.h>

namespace cc::led {

enum class Pattern : uint8_t { Booting, NoWifi, NoTime, Ok, Error };

void begin();
void set(Pattern p);
void tick(uint32_t now_ms);

}  // namespace cc::led
