// size_probe.h — Sonda TLS (solo en el entorno esp32_probe).
//
// Desde la fase 1.5 NimBLE y el servidor web son parte del firmware normal;
// la sonda agrega lo que aún falta medir: una conexión TLS (WiFiClientSecure
// + HTTPClient) con el escaneo BLE en pausa, cada 10 minutos, y registra el
// heap mínimo durante la conexión. Así se mide el binario "completo" y el
// peor caso de RAM antes de escribir sync/ y alerts/ (fase 5).
#pragma once

#include <stdint.h>

#if defined(CC_SIZE_PROBE) && CC_SIZE_PROBE

namespace cc::probe {

void tick(uint32_t now_ms, bool wifi_connected, bool time_valid);

}  // namespace cc::probe

#endif
