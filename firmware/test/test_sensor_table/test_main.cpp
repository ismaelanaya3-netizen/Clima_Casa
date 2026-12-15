// Pruebas nativas de la tabla de sensores y de MacAddr.
#include <unity.h>

#include "ble/sensor_table.h"

using namespace cc;

static SensorTable table;

void setUp() { table.clear(); }
void tearDown() {}

static MacAddr mac(uint8_t last) {
  MacAddr m;
  const uint8_t b[6] = {0xA4, 0xC1, 0x38, 0x00, 0x00, last};
  for (int i = 0; i < 6; ++i) m.b[i] = b[i];
  return m;
}

static bthome::Reading reading(uint8_t pid, int16_t t, uint16_t h) {
  bthome::Reading r;
  r.has_packet_id = true; r.packet_id = pid;
  r.has_temp = true; r.temp_c100 = t;
  r.has_hum = true; r.hum_p100 = h;
  return r;
}

static void test_mac_parse_format() {
  MacAddr m;
  TEST_ASSERT_TRUE(MacAddr::parse("a4:c1:38:12:34:5f", m));
  char s[18];
  m.format(s, sizeof s);
  TEST_ASSERT_EQUAL_STRING("A4:C1:38:12:34:5F", s);
  TEST_ASSERT_TRUE(MacAddr::parse("A4-C1-38-12-34-5F", m));
  TEST_ASSERT_FALSE(MacAddr::parse("A4:C1:38:12:34", m));
  TEST_ASSERT_FALSE(MacAddr::parse("A4:C1:38:12:34:5F:00", m));
  TEST_ASSERT_FALSE(MacAddr::parse("G4:C1:38:12:34:5F", m));
  TEST_ASSERT_FALSE(MacAddr::parse("", m));
  const uint8_t le[6] = {0x5F, 0x34, 0x12, 0x38, 0xC1, 0xA4};
  TEST_ASSERT_TRUE(MacAddr::fromLittleEndian(le) == m);
}

static void test_new_sensor_and_values() {
  TEST_ASSERT_TRUE(table.update(mac(1), -70, reading(1, 2500, 6000), 1000));
  const SensorState* s = table.find(mac(1));
  TEST_ASSERT_NOT_NULL(s);
  TEST_ASSERT_EQUAL_INT16(2500, s->temp_c100);
  TEST_ASSERT_EQUAL_INT8(-70, s->rssi);
  TEST_ASSERT_EQUAL_UINT32(1, s->packets);
  TEST_ASSERT_EQUAL_UINT32(1000, s->last_value_ms);
}

static void test_duplicate_packet_id() {
  table.update(mac(1), -70, reading(7, 2500, 6000), 1000);
  TEST_ASSERT_FALSE(table.update(mac(1), -65, reading(7, 2600, 6100), 2000));
  const SensorState* s = table.find(mac(1));
  TEST_ASSERT_EQUAL_INT16(2500, s->temp_c100);  // el duplicado no cambia valores
  TEST_ASSERT_EQUAL_INT8(-65, s->rssi);         // pero sí RSSI y hora de recepción
  TEST_ASSERT_EQUAL_UINT32(2000, s->last_rx_ms);
  TEST_ASSERT_EQUAL_UINT32(1000, s->last_value_ms);
  TEST_ASSERT_EQUAL_UINT32(1, s->packets);
  TEST_ASSERT_EQUAL_UINT32(2, s->adverts);
  TEST_ASSERT_TRUE(table.update(mac(1), -65, reading(8, 2600, 6100), 3000));
  TEST_ASSERT_EQUAL_INT16(2600, table.find(mac(1))->temp_c100);
}

static void test_partial_packets_merge() {
  table.update(mac(1), -70, reading(1, 2500, 6000), 1000);
  bthome::Reading v;
  v.has_packet_id = true; v.packet_id = 2;
  v.has_voltage = true; v.voltage_mv = 2950;
  table.update(mac(1), -70, v, 2000);
  const SensorState* s = table.find(mac(1));
  TEST_ASSERT_EQUAL_INT16(2500, s->temp_c100);
  TEST_ASSERT_EQUAL_UINT16(2950, s->voltage_mv);
}

static void test_without_packet_id_every_advert_counts() {
  bthome::Reading r = reading(0, 2500, 6000);
  r.has_packet_id = false;
  TEST_ASSERT_TRUE(table.update(mac(1), -70, r, 1000));
  TEST_ASSERT_TRUE(table.update(mac(1), -70, r, 2000));
  TEST_ASSERT_EQUAL_UINT32(2, table.find(mac(1))->packets);
}

static void test_full_table_evicts_oldest() {
  for (size_t i = 0; i < SensorTable::kCapacity; ++i) {
    table.update(mac(static_cast<uint8_t>(i)), -70, reading(1, 2500, 6000), 1000 + i);
  }
  TEST_ASSERT_EQUAL_UINT32(SensorTable::kCapacity, table.size());
  table.update(mac(200), -70, reading(1, 2500, 6000), 99999);
  TEST_ASSERT_EQUAL_UINT32(SensorTable::kCapacity, table.size());
  TEST_ASSERT_NULL(table.find(mac(0)));     // el más antiguo salió
  TEST_ASSERT_NOT_NULL(table.find(mac(1)));
  TEST_ASSERT_NOT_NULL(table.find(mac(200)));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_mac_parse_format);
  RUN_TEST(test_new_sensor_and_values);
  RUN_TEST(test_duplicate_packet_id);
  RUN_TEST(test_partial_packets_merge);
  RUN_TEST(test_without_packet_id_every_advert_counts);
  RUN_TEST(test_full_table_evicts_oldest);
  return UNITY_END();
}
