// size_probe.h — Sonda de tamaño y RAM (solo en el entorno esp32_probe).
//
// Enlaza los componentes pesados de las fases siguientes (NimBLE, servidor
// web asíncrono, ArduinoJson y una conexión TLS) para medir:
//   - el tamaño real del binario (pio run -e esp32_probe -t size)
//   - el heap libre tras iniciar cada componente y el mínimo durante TLS
// Además cuenta los anuncios BTHome (UUID 0xFCD2) recibidos, como adelanto
// de la fase 1.5. No forma parte del firmware normal.
#pragma once

#include <stdint.h>

#if defined(CC_SIZE_PROBE) && CC_SIZE_PROBE

namespace cc::probe {

void begin();
void tick(uint32_t now_ms, bool wifi_connected, bool time_valid);

}  // namespace cc::probe

#endif
