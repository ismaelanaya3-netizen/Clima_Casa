// latest.h — Vista "último valor por canal" (lógica pura).
//
// Combina la definición de canales, la tabla de sensores BLE y (desde la
// fase 2) las lecturas RTD, y produce lo que publican /api/latest, el
// dashboard y el canal Roku. Los sensores BTHome que no corresponden a
// ningún canal se listan aparte ("unassigned") para poder leer su MAC.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "app_config.h"
#include "ble/sensor_table.h"
#include "core/channels.h"

namespace cc {

// Lectura de una PT100 (la produce rtd/ en la fase 2).
struct RtdSample {
  bool valid = false;
  int16_t temp_c100 = 0;
  uint32_t last_ms = 0;
};

struct LatestChannel {
  const char* id = nullptr;
  const char* name = nullptr;
  bool has_t = false;
  int16_t t_c100 = 0;   // ya con offset de calibración
  bool has_h = false;
  uint16_t h_p100 = 0;  // ya con offset, recortada a 0..100 %
  bool has_bat = false;
  uint8_t bat = 0;
  bool has_rssi = false;
  int8_t rssi = 0;
  bool has_age = false;
  uint32_t age_s = 0;   // antigüedad del último valor
  bool ok = false;      // hay valor y no está vencido (cfg::kSensorStaleS)
};

struct LatestUnassigned {
  MacAddr mac;
  bool has_t = false;
  int16_t t_c100 = 0;
  bool has_h = false;
  uint16_t h_p100 = 0;
  bool has_bat = false;
  uint8_t bat = 0;
  int8_t rssi = 0;
  uint32_t age_s = 0;
};

struct LatestView {
  LatestChannel ch[cfg::kChannels];
  size_t n_ch = 0;
  LatestUnassigned un[cfg::kMaxTrackedSensors];
  size_t n_un = 0;
  int ext_index = -1;  // canal exterior (cfg::kExteriorChannelId) o -1
};

// rtd: arreglo de cfg::kRtdChannels lecturas, o nullptr si aún no hay RTD.
void buildLatest(const Channels& channels, const SensorTable& sensors, const RtdSample* rtd,
                 uint32_t now_ms, LatestView& out);

// Diferencia canal − exterior en °C × 100. false si alguno no está ok o si i
// es el propio canal exterior.
bool deltaExt(const LatestView& v, size_t i, int16_t& out_c100);

}  // namespace cc
