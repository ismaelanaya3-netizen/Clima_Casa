// ble_scanner.h — Escaneo BLE pasivo continuo con NimBLE.
//
// Cada anuncio con Service Data 0xFCD2 se decodifica (BTHome v2) en la tarea
// del host NimBLE y actualiza la tabla de sensores. El resto del firmware lee
// una copia de la tabla con copyTable().
//
// pause()/resume(): las conexiones TLS (sincronización y Telegram) pausan el
// escaneo para liberar RAM y radio.
#pragma once

#include <stdint.h>

#include "ble/sensor_table.h"

namespace cc::ble {

struct Stats {
  uint32_t adverts;     // anuncios recibidos (todos)
  uint32_t bthome;      // con Service Data 0xFCD2
  uint32_t packets;     // paquetes BTHome nuevos (sin duplicados)
  uint32_t duplicates;  // mismo packet id que el anterior
  uint32_t encrypted;   // descartados por cifrado
  uint32_t invalid;     // versión incorrecta / vacíos
  uint32_t partial;     // cortados (objeto desconocido o truncado)
};

void begin();
// Reanuda el escaneo si se detuvo sin que nadie lo pausara.
void tick(uint32_t now_ms);
void pause();
void resume();
bool scanning();

// Copia la tabla completa (protegida contra la tarea de NimBLE).
void copyTable(SensorTable& out);
Stats stats();

}  // namespace cc::ble
