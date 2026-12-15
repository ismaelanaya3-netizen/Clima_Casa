// log_ring.h — Anillo fijo con los últimos N eventos de log.
//
// Lógica pura (sin Arduino ni FreeRTOS): se prueba en nativo. La protección
// entre tareas la pone system/log.cpp.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "app_config.h"

namespace cc {

enum class LogLevel : uint8_t { Error = 0, Warn = 1, Info = 2, Debug = 3 };

const char* logLevelName(LogLevel lvl);   // "E", "W", "I", "D"

struct LogEntry {
  uint32_t uptime_s;  // segundos desde el arranque
  uint32_t epoch;     // UTC; 0 si aún no había hora válida
  LogLevel level;
  char msg[cfg::kLogMsgLen];
};

class LogRing {
 public:
  static constexpr size_t kCapacity = cfg::kLogRingEntries;

  // Copia msg truncándolo a kLogMsgLen-1 bytes (siempre termina en '\0').
  void push(uint32_t uptime_s, uint32_t epoch, LogLevel lvl, const char* msg);

  size_t size() const { return count_; }
  size_t capacity() const { return kCapacity; }
  uint32_t total() const { return total_; }  // eventos registrados desde el arranque

  // i = 0 es el más antiguo; i = size()-1 el más reciente. Requiere i < size().
  const LogEntry& at(size_t i) const;

  void clear();

 private:
  LogEntry buf_[kCapacity] = {};
  size_t head_ = 0;   // próxima posición a escribir
  size_t count_ = 0;
  uint32_t total_ = 0;
};

}  // namespace cc
