#include "status_led.h"

#include <Arduino.h>

#include "board_pins.h"

namespace cc::led {

namespace {

// Cada patrón es una secuencia de duraciones en ms, alternando encendido y
// apagado y empezando por encendido. Se repite en bucle.
struct Seq {
  const uint16_t* steps;
  uint8_t len;
};

constexpr uint16_t kBooting[] = {100, 100};
constexpr uint16_t kNoWifi[] = {500, 500};
constexpr uint16_t kNoTime[] = {80, 150, 80, 1690};
constexpr uint16_t kOk[] = {40, 2960};
constexpr uint16_t kError[] = {1000, 0};

Seq seqFor(Pattern p) {
  switch (p) {
    case Pattern::Booting: return {kBooting, 2};
    case Pattern::NoWifi:  return {kNoWifi, 2};
    case Pattern::NoTime:  return {kNoTime, 4};
    case Pattern::Ok:      return {kOk, 2};
    case Pattern::Error:   return {kError, 2};
  }
  return {kError, 2};
}

Pattern g_pattern = Pattern::Booting;
uint8_t g_step = 0;
uint32_t g_step_start_ms = 0;

void write(bool on) {
  const bool level = pins::STATUS_LED_ACTIVE_HIGH ? on : !on;
  digitalWrite(pins::STATUS_LED, level ? HIGH : LOW);
}

}  // namespace

void begin() {
  pinMode(pins::STATUS_LED, OUTPUT);
  write(true);
  g_step = 0;
  g_step_start_ms = millis();
}

void set(Pattern p) {
  if (p == g_pattern) return;
  g_pattern = p;
  g_step = 0;
  g_step_start_ms = millis();
  write(true);
}

void tick(uint32_t now_ms) {
  const Seq s = seqFor(g_pattern);
  if (now_ms - g_step_start_ms < s.steps[g_step]) return;
  g_step_start_ms = now_ms;
  g_step = static_cast<uint8_t>((g_step + 1) % s.len);
  // Paso par = encendido; un paso de 0 ms se salta (encendido fijo).
  if (s.steps[g_step] == 0) g_step = static_cast<uint8_t>((g_step + 1) % s.len);
  write((g_step % 2) == 0);
}

}  // namespace cc::led
