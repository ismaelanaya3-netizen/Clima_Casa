// rtd_manager.h — Lectura periódica de las 2 PT100 (MAX31865), sin bloquear.
//
// Cada cfg::kRtdReadEveryMs: bias ON → 10 ms → one-shot → 65 ms → lectura →
// bias OFF, en los dos canales a la vez (buses independientes HSPI/VSPI). La
// espera se reparte entre vueltas del loop.
//
// Una lectura con falla del MAX31865, con SPI inconsistente o fuera del rango
// plausible marca el canal como inválido: no se publica ni se guarda un valor
// basura. Cada lectura se imprime por serial (T, R y raw).
#pragma once

#include <stdint.h>

#include "app_config.h"
#include "core/latest.h"

namespace cc::rtd {

enum class Health : uint8_t {
  NotStarted,  // aún no hay lectura
  Ok,
  Fault,       // el MAX31865 reportó una falla (ver fault)
  SpiError,    // configuración no coincide o lecturas dobles distintas
  OutOfRange,  // T fuera de [kRtdMinValidC, kRtdMaxValidC]
};

const char* healthName(Health h);

struct ChannelStatus {
  Health health = Health::NotStarted;
  bool valid = false;
  float temp_c = 0;
  float ohms = 0;
  uint16_t raw = 0;
  uint8_t fault = 0;          // último registro de fallas distinto de 0
  uint8_t config_read = 0;    // último registro de configuración leído
  uint32_t last_ok_ms = 0;
  uint32_t reads = 0;
  uint32_t faults = 0;
  uint32_t spi_errors = 0;
  uint32_t out_of_range = 0;
};

void begin();
void tick(uint32_t now_ms);

// Copias protegidas (las lee la tarea del servidor web).
void samples(RtdSample out[cfg::kRtdChannels]);
ChannelStatus status(uint8_t index);

}  // namespace cc::rtd
