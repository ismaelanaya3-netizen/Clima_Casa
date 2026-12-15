#include "rtd_manager.h"

#include <Arduino.h>
#include <math.h>

#include "board_pins.h"
#include "rtd/max31865.h"
#include "rtd/pt100.h"
#include "system/log.h"

namespace cc::rtd {

namespace {

const char* const kNames[cfg::kRtdChannels] = {"RTD1 culata", "RTD2 exterior"};

Max31865 g_dev[cfg::kRtdChannels] = {
    Max31865(HSPI, pins::RTD1_SCK, pins::RTD1_MISO, pins::RTD1_MOSI, pins::RTD1_CS),
    Max31865(VSPI, pins::RTD2_SCK, pins::RTD2_MISO, pins::RTD2_MOSI, pins::RTD2_CS),
};

enum class Phase : uint8_t { Idle, Bias, Converting };
Phase g_phase = Phase::Idle;
uint32_t g_phase_start_ms = 0;
uint32_t g_last_cycle_ms = 0;
bool g_first_cycle = true;
// Canales que arrancaron bien el ciclo actual (los otros no se leen).
bool g_active[cfg::kRtdChannels] = {};

portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;
ChannelStatus g_status[cfg::kRtdChannels];

void publish(uint8_t i, const ChannelStatus& s) {
  portENTER_CRITICAL(&g_mux);
  g_status[i] = s;
  portEXIT_CRITICAL(&g_mux);
}

ChannelStatus current(uint8_t i) {
  portENTER_CRITICAL(&g_mux);
  const ChannelStatus s = g_status[i];
  portEXIT_CRITICAL(&g_mux);
  return s;
}

void logReading(uint8_t i, const ChannelStatus& s) {
  switch (s.health) {
    case Health::Ok:
      LOGI("rtd", "%s: T=%.2f °C  R=%.2f Ω  raw=%u", kNames[i], s.temp_c, s.ohms, s.raw);
      break;
    case Health::OutOfRange:
      LOGW("rtd", "%s: fuera de rango T=%.2f °C R=%.2f Ω raw=%u (¿sonda abierta o en corto?)",
           kNames[i], s.temp_c, s.ohms, s.raw);
      break;
    case Health::Fault: {
      char txt[96];
      pt100::describeFaults(s.fault, txt, sizeof txt);
      LOGW("rtd", "%s: falla 0x%02X: %s (R=%.2f Ω raw=%u)", kNames[i], s.fault, txt, s.ohms,
           s.raw);
      break;
    }
    case Health::SpiError:
      LOGE("rtd", "%s: error SPI (config leída 0x%02X); revisar cableado/velocidad", kNames[i],
           s.config_read);
      break;
    case Health::NotStarted:
      break;
  }
}

// Lee un canal al final de la conversión y actualiza su estado.
void finishChannel(uint8_t i, uint32_t now_ms) {
  Max31865& dev = g_dev[i];
  ChannelStatus s = current(i);
  ++s.reads;

  uint16_t raw = 0;
  const Max31865::ReadResult rr = dev.readRtd(raw);
  dev.biasOff();

  if (rr == Max31865::ReadResult::SpiMismatch) {
    s.health = Health::SpiError;
    s.valid = false;
    ++s.spi_errors;
  } else {
    s.raw = raw;
    s.ohms = pt100::rawToOhms(raw, cfg::kRtdRefOhms);
    s.temp_c = pt100::ohmsToCelsius(s.ohms, cfg::kRtdR0Ohms);
    if (rr == Max31865::ReadResult::Fault) {
      s.fault = dev.readFaultStatus();
      dev.clearFaults();
      s.health = Health::Fault;
      s.valid = false;
      ++s.faults;
    } else if (!isfinite(s.temp_c) || s.temp_c < cfg::kRtdMinValidC ||
               s.temp_c > cfg::kRtdMaxValidC) {
      s.health = Health::OutOfRange;
      s.valid = false;
      ++s.out_of_range;
    } else {
      s.health = Health::Ok;
      s.valid = true;
      s.last_ok_ms = now_ms;
    }
  }
  publish(i, s);
  logReading(i, s);
}

// Al inicio de cada ciclo: comprobar que el chip responde y encender el bias.
void startChannel(uint8_t i) {
  Max31865& dev = g_dev[i];
  g_active[i] = false;
  if (!dev.verifyConfig()) {
    ChannelStatus s = current(i);
    ++s.reads;
    ++s.spi_errors;
    s.health = Health::SpiError;
    s.valid = false;
    s.config_read = dev.lastConfigRead();
    publish(i, s);
    logReading(i, s);
    return;
  }
  dev.biasOn();
  g_active[i] = true;
}

}  // namespace

const char* healthName(Health h) {
  switch (h) {
    case Health::NotStarted: return "not_started";
    case Health::Ok:         return "ok";
    case Health::Fault:      return "fault";
    case Health::SpiError:   return "spi_error";
    case Health::OutOfRange: return "out_of_range";
  }
  return "?";
}

void begin() {
  for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) {
    const bool ok = g_dev[i].begin(cfg::kRtdWires, cfg::kRtdFilter50Hz, cfg::kRtdSpiHz);
    ChannelStatus s;
    s.config_read = g_dev[i].lastConfigRead();
    publish(i, s);
    if (ok) {
      LOGI("rtd", "%s: MAX31865 listo (%u hilos, Rref %.1f Ω, %lu Hz, config 0x%02X)", kNames[i],
           cfg::kRtdWires, cfg::kRtdRefOhms, static_cast<unsigned long>(cfg::kRtdSpiHz),
           s.config_read);
    } else {
      LOGE("rtd", "%s: el MAX31865 no responde (config leída 0x%02X)", kNames[i],
           s.config_read);
    }
  }
}

void tick(uint32_t now_ms) {
  switch (g_phase) {
    case Phase::Idle:
      if (g_first_cycle || now_ms - g_last_cycle_ms >= cfg::kRtdReadEveryMs) {
        g_first_cycle = false;
        g_last_cycle_ms = now_ms;
        for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) startChannel(i);
        g_phase = Phase::Bias;
        g_phase_start_ms = now_ms;
      }
      break;

    case Phase::Bias:
      if (now_ms - g_phase_start_ms >= cfg::kRtdBiasSettleMs) {
        for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) {
          if (g_active[i]) g_dev[i].startOneShot();
        }
        g_phase = Phase::Converting;
        g_phase_start_ms = now_ms;
      }
      break;

    case Phase::Converting:
      if (now_ms - g_phase_start_ms >= cfg::kRtdConversionMs) {
        for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) {
          if (g_active[i]) finishChannel(i, now_ms);
        }
        g_phase = Phase::Idle;
      }
      break;
  }
}

void samples(RtdSample out[cfg::kRtdChannels]) {
  portENTER_CRITICAL(&g_mux);
  for (uint8_t i = 0; i < cfg::kRtdChannels; ++i) {
    out[i].valid = g_status[i].valid;
    out[i].temp_c100 = static_cast<int16_t>(lroundf(g_status[i].temp_c * 100.0f));
    out[i].last_ms = g_status[i].last_ok_ms;
  }
  portEXIT_CRITICAL(&g_mux);
}

ChannelStatus status(uint8_t index) {
  if (index >= cfg::kRtdChannels) return ChannelStatus{};
  return current(index);
}

}  // namespace cc::rtd
