// main.cpp — Orquestación. Fase 0: esqueleto mínimo para validar la cadena
// de compilación. La lógica llega en la fase 1.
#include <Arduino.h>

#include "app_config.h"

void setup() {
  Serial.begin(115200);
  Serial.printf("\n%s %s — fase 0\n", FW_NAME, FW_VERSION);
}

void loop() { delay(1000); }
