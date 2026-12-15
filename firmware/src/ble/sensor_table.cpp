#include "sensor_table.h"

namespace cc {

SensorState* SensorTable::slotFor(const MacAddr& mac) {
  for (size_t i = 0; i < count_; ++i) {
    if (items_[i].mac == mac) return &items_[i];
  }
  SensorState* slot;
  if (count_ < kCapacity) {
    slot = &items_[count_++];
  } else {
    // Llena: reemplazar el sensor que lleva más tiempo sin transmitir.
    slot = &items_[0];
    for (size_t i = 1; i < count_; ++i) {
      if (items_[i].last_rx_ms < slot->last_rx_ms) slot = &items_[i];
    }
  }
  *slot = SensorState{};
  slot->mac = mac;
  return slot;
}

bool SensorTable::update(const MacAddr& mac, int8_t rssi, const bthome::Reading& r,
                         uint32_t now_ms) {
  SensorState* s = slotFor(mac);
  s->rssi = rssi;
  s->last_rx_ms = now_ms;
  ++s->adverts;

  if (r.has_packet_id) {
    if (s->has_pid && s->last_pid == r.packet_id) return false;  // duplicado
    s->has_pid = true;
    s->last_pid = r.packet_id;
  }
  ++s->packets;

  // pvvx puede alternar paquetes (p. ej. T/H/batería y voltaje): se actualiza
  // solo lo que trae cada uno.
  if (r.has_temp) { s->has_temp = true; s->temp_c100 = r.temp_c100; }
  if (r.has_hum) { s->has_hum = true; s->hum_p100 = r.hum_p100; }
  if (r.has_battery) { s->has_battery = true; s->battery_pct = r.battery_pct; }
  if (r.has_voltage) { s->has_voltage = true; s->voltage_mv = r.voltage_mv; }
  if (r.hasMeasurement()) s->last_value_ms = now_ms;
  return true;
}

const SensorState* SensorTable::find(const MacAddr& mac) const {
  for (size_t i = 0; i < count_; ++i) {
    if (items_[i].mac == mac) return &items_[i];
  }
  return nullptr;
}

}  // namespace cc
