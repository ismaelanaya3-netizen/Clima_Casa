// sensor_table.h — Último estado de cada sensor BTHome visto, por MAC.
//
// Lógica pura (el tiempo se inyecta en ms): se prueba en nativo. La
// protección entre tareas la pone ble/ble_scanner.cpp.
//
// Duplicados: pvvx repite cada medición en varios anuncios con el mismo
// packet id. Un anuncio con el mismo packet id que el anterior solo refresca
// RSSI y hora de recepción; no cuenta como paquete nuevo.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "app_config.h"
#include "ble/bthome_parser.h"
#include "ble/mac_addr.h"

namespace cc {

struct SensorState {
  MacAddr mac;
  bool has_temp = false;
  int16_t temp_c100 = 0;
  bool has_hum = false;
  uint16_t hum_p100 = 0;
  bool has_battery = false;
  uint8_t battery_pct = 0;
  bool has_voltage = false;
  uint16_t voltage_mv = 0;
  int8_t rssi = 0;
  uint32_t last_rx_ms = 0;     // último anuncio (incluye duplicados)
  uint32_t last_value_ms = 0;  // último paquete nuevo con mediciones
  uint32_t packets = 0;        // paquetes distintos (por packet id)
  uint32_t adverts = 0;        // anuncios recibidos (con duplicados)
  bool has_pid = false;
  uint8_t last_pid = 0;
};

class SensorTable {
 public:
  static constexpr size_t kCapacity = cfg::kMaxTrackedSensors;

  // Aplica una lectura. Devuelve true si fue un paquete nuevo (no duplicado).
  // Si la tabla está llena, reemplaza al sensor con la recepción más antigua.
  bool update(const MacAddr& mac, int8_t rssi, const bthome::Reading& r, uint32_t now_ms);

  const SensorState* find(const MacAddr& mac) const;
  size_t size() const { return count_; }
  const SensorState& at(size_t i) const { return items_[i]; }
  void clear() { count_ = 0; }

 private:
  SensorState* slotFor(const MacAddr& mac);

  SensorState items_[kCapacity];
  size_t count_ = 0;
};

}  // namespace cc
