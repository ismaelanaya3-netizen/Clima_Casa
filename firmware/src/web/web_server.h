// web_server.h — Servidor HTTP (ESPAsyncWebServer) en el puerto 80.
//
// Fase 1.5:
//   GET /            página mínima con tarjetas (embebida en el firmware)
//   GET /api/latest  último valor por canal (formato estable, "v": 1)
//   GET /api/status  diagnóstico: heap, WiFi, hora, BLE, RTD, eventos
// La API completa y el dashboard desde LittleFS llegan en la fase 4.
#pragma once

#include "core/channels.h"

namespace cc::web {

// channels debe vivir mientras exista el servidor.
void begin(const Channels* channels);

}  // namespace cc::web
