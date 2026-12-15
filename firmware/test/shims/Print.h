// Print.h — Reemplazo mínimo de la clase Print de Arduino para pruebas nativas.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include <string>

class Print {
 public:
  virtual ~Print() = default;
  virtual size_t write(uint8_t c) = 0;
  virtual size_t write(const uint8_t* buf, size_t n) {
    for (size_t i = 0; i < n; ++i) write(buf[i]);
    return n;
  }
};

// Print que acumula en un std::string.
class StringPrint : public Print {
 public:
  std::string s;
  size_t write(uint8_t c) override {
    s.push_back(static_cast<char>(c));
    return 1;
  }
  using Print::write;
};
