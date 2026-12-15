// time_sync.h — Hora por NTP.
//
// Se arranca SNTP la primera vez que hay WiFi; después el propio SNTP se
// resincroniza cada cfg::kNtpResyncMs (6 h). La zona horaria (COT5) se fija
// para mostrar; los datos se guardan siempre en UTC.
//
// Mientras valid() sea false NO se deben guardar datos (solo mostrar en vivo).
#pragma once

#include <stdint.h>

namespace cc::timesync {

void begin();
void tick(uint32_t now_ms, bool wifi_connected);

bool valid();             // la hora del sistema ya es confiable
uint32_t now();           // epoch UTC, o 0 si no es válida
uint32_t lastSyncEpoch(); // epoch UTC de la última sincronización (0 = nunca)
uint32_t syncCount();

}  // namespace cc::timesync
