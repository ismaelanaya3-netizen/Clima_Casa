// time_util.h — Utilidades de tiempo puras (sin Arduino): se prueban en nativo.
//
// Todo el almacenamiento es en UTC (epoch). El desfase local solo se usa para
// mostrar. Colombia no tiene horario de verano, así que basta un desfase fijo.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace cc::timeutil {

struct Civil {
  int16_t year;
  uint8_t month;   // 1..12
  uint8_t day;     // 1..31
  uint8_t hour;    // 0..23
  uint8_t minute;  // 0..59
  uint8_t second;  // 0..59
};

// true si epoch es posterior al umbral de "hora válida" (NTP ya sincronizó).
bool isValidEpoch(uint32_t epoch);

// Inicio de la ventana que contiene a epoch (alineada a múltiplos de window_s
// desde el epoch, es decir :00, :05, … para 300 s). window_s > 0.
uint32_t windowStart(uint32_t epoch, uint32_t window_s);

// Fecha y hora civil de epoch + offset_s (offset_s = -18000 para Colombia).
Civil toCivil(int64_t epoch, int32_t offset_s);

// AAAAMMDD de epoch + offset_s, p. ej. 20261215.
uint32_t yyyymmdd(int64_t epoch, int32_t offset_s);

// ISO 8601 con desfase: "2026-12-15T08:05:00-05:00" (o "Z" si offset_s == 0).
// Devuelve la longitud escrita (sin terminador), o 0 si el buffer no alcanza
// (se requieren 26 bytes).
size_t formatIso(char* out, size_t out_len, int64_t epoch, int32_t offset_s);

}  // namespace cc::timeutil
