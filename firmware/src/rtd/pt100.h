// pt100.h — Conversión MAX31865 → resistencia → temperatura (lógica pura).
//
// raw: valor de 15 bits del registro RTD (ya sin el bit de falla).
// R = raw / 32768 × Rref.
// Temperatura por Callendar-Van Dusen (IEC 60751): para T ≥ 0 se resuelve la
// cuadrática; para T < 0 se usa la aproximación polinómica habitual
// (la misma de la nota de aplicación de Maxim / librería de Adafruit).
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace cc::pt100 {

float rawToOhms(uint16_t raw15, float rref_ohms);
float ohmsToCelsius(float ohms, float r0_ohms);

// Bits del registro de fallas (0x07) del MAX31865.
constexpr uint8_t kFaultHighThreshold = 0x80;
constexpr uint8_t kFaultLowThreshold  = 0x40;
constexpr uint8_t kFaultRefinHigh     = 0x20;  // REFIN- > 0,85 × VBIAS
constexpr uint8_t kFaultRefinLow      = 0x10;  // REFIN- < 0,85 × VBIAS (FORCE- abierto)
constexpr uint8_t kFaultRtdinLow      = 0x08;  // RTDIN- < 0,85 × VBIAS (FORCE- abierto)
constexpr uint8_t kFaultOverUnderVolt = 0x04;  // sobre/bajo voltaje en las entradas

// Describe las fallas presentes: "umbral alto, REFIN- bajo". Devuelve la
// longitud escrita. Con status 0 escribe "ninguna".
size_t describeFaults(uint8_t status, char* out, size_t out_len);

}  // namespace cc::pt100
