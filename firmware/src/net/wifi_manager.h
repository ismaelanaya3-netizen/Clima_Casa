// wifi_manager.h — WiFi en modo estación con reconexión propia, sin bloquear.
//
// tick() nunca espera: el escaneo BLE y el resto del loop siguen funcionando
// mientras no hay red. Los reintentos usan backoff exponencial
// (cfg::kWifiBackoffMinMs … cfg::kWifiBackoffMaxMs).
//
// Importante con BLE activo: el ahorro de energía del módem WiFi debe quedar
// encendido (WiFi.setSleep(true)); de lo contrario el coexistidor aborta.
#pragma once

#include <stdint.h>

namespace cc::wifi {

enum class State : uint8_t { Idle, Connecting, Connected, Backoff };

void begin(const char* ssid, const char* pass);
void tick(uint32_t now_ms);

bool connected();
State state();
const char* stateName();
int8_t rssi();                // dBm; 0 si no hay conexión
uint32_t reconnects();        // conexiones logradas después de la primera
uint32_t connectedSinceMs();  // millis() de la última conexión; 0 si no hay
void ipString(char* out, uint8_t len);  // "192.168.1.50" o "-"

}  // namespace cc::wifi
