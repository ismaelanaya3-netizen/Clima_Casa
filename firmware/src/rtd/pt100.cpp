#include "pt100.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

namespace cc::pt100 {

namespace {
constexpr float kA = 3.9083e-3f;
constexpr float kB = -5.775e-7f;
}  // namespace

float rawToOhms(uint16_t raw15, float rref_ohms) {
  return static_cast<float>(raw15) * rref_ohms / 32768.0f;
}

float ohmsToCelsius(float ohms, float r0_ohms) {
  // T ≥ 0 °C: R = R0 (1 + A·T + B·T²) → T = (−A + √(A² − 4B(1 − R/R0))) / 2B
  const float disc = kA * kA - 4.0f * kB * (1.0f - ohms / r0_ohms);
  if (disc >= 0.0f) {
    const float t = (-kA + sqrtf(disc)) / (2.0f * kB);
    if (t >= 0.0f) return t;
  }
  // T < 0 °C: polinomio en R normalizada a 100 Ω.
  const float r = ohms / r0_ohms * 100.0f;
  float rpoly = r;
  float t = -242.02f;
  t += 2.2228f * rpoly;
  rpoly *= r;
  t += 2.5859e-3f * rpoly;
  rpoly *= r;
  t -= 4.8260e-6f * rpoly;
  rpoly *= r;
  t -= 2.8183e-8f * rpoly;
  rpoly *= r;
  t += 1.5243e-10f * rpoly;
  return t;
}

size_t describeFaults(uint8_t status, char* out, size_t out_len) {
  if (out == nullptr || out_len == 0) return 0;
  out[0] = '\0';
  if (status == 0) return static_cast<size_t>(snprintf(out, out_len, "ninguna"));
  struct Bit {
    uint8_t mask;
    const char* text;
  };
  static const Bit kBits[] = {
      {kFaultHighThreshold, "umbral alto"},
      {kFaultLowThreshold, "umbral bajo"},
      {kFaultRefinHigh, "REFIN- alto"},
      {kFaultRefinLow, "REFIN- bajo (FORCE- abierto)"},
      {kFaultRtdinLow, "RTDIN- bajo (FORCE- abierto)"},
      {kFaultOverUnderVolt, "sobre/bajo voltaje"},
  };
  size_t n = 0;
  for (const Bit& b : kBits) {
    if (!(status & b.mask)) continue;
    const int w = snprintf(out + n, out_len - n, "%s%s", n ? ", " : "", b.text);
    if (w < 0 || static_cast<size_t>(w) >= out_len - n) return strlen(out);
    n += static_cast<size_t>(w);
  }
  if (n == 0) n = static_cast<size_t>(snprintf(out, out_len, "desconocida (0x%02X)", status));
  return n;
}

}  // namespace cc::pt100
