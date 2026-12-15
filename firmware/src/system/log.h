// log.h — Logs por serial con niveles + anillo con los últimos N eventos.
//
// Uso:  LOGI("wifi", "conectado, RSSI %d", rssi);
// Seguro entre tareas (mutex). NO llamar desde una ISR.
#pragma once

#include <stddef.h>

#include "app_config.h"
#include "log_ring.h"

namespace cc::log {

void begin();

void write(LogLevel lvl, const char* tag, const char* fmt, ...)
    __attribute__((format(printf, 3, 4)));

// Copia los eventos del anillo (del más antiguo al más reciente) a out.
// Devuelve cuántos copió. Pensado para /api/status.
size_t snapshot(LogEntry* out, size_t max);

uint32_t total();  // eventos registrados desde el arranque

}  // namespace cc::log

// El filtro por nivel es en compilación: los LOGD desaparecen del binario
// cuando CC_LOG_LEVEL < 3.
#define CC_LOG_AT(n, lvl, tag, ...)                          \
  do {                                                       \
    if (CC_LOG_LEVEL >= (n)) cc::log::write(lvl, tag, __VA_ARGS__); \
  } while (0)

#define LOGE(tag, ...) CC_LOG_AT(0, cc::LogLevel::Error, tag, __VA_ARGS__)
#define LOGW(tag, ...) CC_LOG_AT(1, cc::LogLevel::Warn, tag, __VA_ARGS__)
#define LOGI(tag, ...) CC_LOG_AT(2, cc::LogLevel::Info, tag, __VA_ARGS__)
#define LOGD(tag, ...) CC_LOG_AT(3, cc::LogLevel::Debug, tag, __VA_ARGS__)
