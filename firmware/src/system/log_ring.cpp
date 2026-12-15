#include "log_ring.h"

#include <string.h>

namespace cc {

const char* logLevelName(LogLevel lvl) {
  switch (lvl) {
    case LogLevel::Error: return "E";
    case LogLevel::Warn:  return "W";
    case LogLevel::Info:  return "I";
    case LogLevel::Debug: return "D";
  }
  return "?";
}

void LogRing::push(uint32_t uptime_s, uint32_t epoch, LogLevel lvl, const char* msg) {
  LogEntry& e = buf_[head_];
  e.uptime_s = uptime_s;
  e.epoch = epoch;
  e.level = lvl;
  if (msg == nullptr) msg = "";
  strncpy(e.msg, msg, sizeof(e.msg) - 1);
  e.msg[sizeof(e.msg) - 1] = '\0';

  head_ = (head_ + 1) % kCapacity;
  if (count_ < kCapacity) ++count_;
  ++total_;
}

const LogEntry& LogRing::at(size_t i) const {
  // El más antiguo está en head_ cuando el anillo está lleno, o en 0 si no.
  const size_t oldest = (count_ < kCapacity) ? 0 : head_;
  return buf_[(oldest + i) % kCapacity];
}

void LogRing::clear() {
  head_ = 0;
  count_ = 0;
}

}  // namespace cc
