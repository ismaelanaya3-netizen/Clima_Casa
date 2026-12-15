// channels.h — Definición de los puntos de medición (lógica pura).
//
// Fase 1.5: tabla por defecto en código (channels.cpp). En la fase 3 pasa a
// /config.json en LittleFS, editable por la API; esta tabla queda como valor
// por defecto.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "app_config.h"
#include "ble/mac_addr.h"

namespace cc {

enum class ChannelKind : uint8_t { Ble, Rtd };

struct Channel {
  const char* id;       // identificador estable (API, Sheets, TV)
  const char* name;     // nombre para mostrar
  ChannelKind kind;
  MacAddr mac;          // solo BLE; cero = sin asignar
  uint8_t rtd_index;    // solo RTD: 0 = RTD #1, 1 = RTD #2
  int16_t t_offset_c100;  // calibración (fase 3: desde config.json)
  int16_t h_offset_p100;
};

class Channels {
 public:
  // Carga la tabla por defecto (MACs desde kDefaultMacs en channels.cpp).
  void loadDefaults();

  size_t size() const { return count_; }
  const Channel& at(size_t i) const { return items_[i]; }
  Channel& at(size_t i) { return items_[i]; }

  // Índice del canal o -1.
  int indexOf(const char* id) const;
  int indexOfMac(const MacAddr& mac) const;

 private:
  Channel items_[cfg::kChannels] = {};
  size_t count_ = 0;
};

}  // namespace cc
