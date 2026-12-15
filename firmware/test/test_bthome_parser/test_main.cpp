// Pruebas nativas del parser BTHome v2.
// Tramas = Service Data del UUID 0xFCD2 sin el UUID (empiezan por el byte de info).
#include <unity.h>

#include "ble/bthome_parser.h"

using namespace cc::bthome;

void setUp() {}
void tearDown() {}

// Trama típica de pvvx: pid 0xA5, batería 92 %, 27,84 °C, 61,20 %.
static const uint8_t kPvvx[] = {0x40, 0x00, 0xA5, 0x01, 0x5C, 0x02, 0xE0, 0x0A, 0x03, 0xE8, 0x17};

static void test_pvvx_frame() {
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(kPvvx, sizeof kPvvx, r));
  TEST_ASSERT_TRUE(r.has_packet_id);
  TEST_ASSERT_EQUAL_UINT8(0xA5, r.packet_id);
  TEST_ASSERT_TRUE(r.has_battery);
  TEST_ASSERT_EQUAL_UINT8(92, r.battery_pct);
  TEST_ASSERT_TRUE(r.has_temp);
  TEST_ASSERT_EQUAL_INT16(2784, r.temp_c100);
  TEST_ASSERT_TRUE(r.has_hum);
  TEST_ASSERT_EQUAL_UINT16(6120, r.hum_p100);
  TEST_ASSERT_FALSE(r.has_voltage);
  TEST_ASSERT_FALSE(r.trigger_based);
  TEST_ASSERT_EQUAL_UINT8(4, r.objects);
}

static void test_negative_temperature_and_voltage() {
  // -5,25 °C = -525 = 0xFDF3; 2,950 V = 2950 = 0x0B86
  const uint8_t f[] = {0x40, 0x02, 0xF3, 0xFD, 0x0C, 0x86, 0x0B};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(f, sizeof f, r));
  TEST_ASSERT_EQUAL_INT16(-525, r.temp_c100);
  TEST_ASSERT_TRUE(r.has_voltage);
  TEST_ASSERT_EQUAL_UINT16(2950, r.voltage_mv);
  TEST_ASSERT_FALSE(r.has_packet_id);
}

static void test_encrypted_is_rejected() {
  const uint8_t f[] = {0x41, 0x02, 0xE0, 0x0A, 1, 2, 3, 4, 5, 6, 7, 8};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Encrypted, parse(f, sizeof f, r));
  TEST_ASSERT_FALSE(usable(Status::Encrypted));
  TEST_ASSERT_FALSE(r.hasMeasurement());
}

static void test_wrong_version_is_rejected() {
  const uint8_t v1[] = {0x20, 0x02, 0xE0, 0x0A};  // versión 1
  Reading r;
  TEST_ASSERT_EQUAL(Status::BadVersion, parse(v1, sizeof v1, r));
}

static void test_trigger_flag() {
  const uint8_t f[] = {0x44, 0x01, 0x50};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(f, sizeof f, r));
  TEST_ASSERT_TRUE(r.trigger_based);
}

static void test_empty_and_info_only() {
  Reading r;
  TEST_ASSERT_EQUAL(Status::Empty, parse(nullptr, 0, r));
  const uint8_t info[] = {0x40};
  TEST_ASSERT_EQUAL(Status::Ok, parse(info, 1, r));
  TEST_ASSERT_FALSE(r.hasMeasurement());
}

static void test_truncated_keeps_previous_objects() {
  const uint8_t f[] = {0x40, 0x01, 0x5C, 0x02, 0xE0};  // temperatura sin su 2.º byte
  Reading r;
  TEST_ASSERT_EQUAL(Status::Truncated, parse(f, sizeof f, r));
  TEST_ASSERT_TRUE(usable(Status::Truncated));
  TEST_ASSERT_TRUE(r.has_battery);
  TEST_ASSERT_FALSE(r.has_temp);
}

static void test_unknown_object_stops_but_keeps_previous() {
  const uint8_t f[] = {0x40, 0x02, 0xE0, 0x0A, 0x30, 0x99, 0x03, 0xE8, 0x17};  // 0x30 no existe
  Reading r;
  TEST_ASSERT_EQUAL(Status::UnknownObject, parse(f, sizeof f, r));
  TEST_ASSERT_TRUE(r.has_temp);
  TEST_ASSERT_FALSE(r.has_hum);  // estaba después del desconocido
}

static void test_skips_known_unused_objects() {
  // presión (0x04, 3 B) y conteo 4 B (0x3E) antes de la humedad
  const uint8_t f[] = {0x40, 0x04, 0x13, 0x8A, 0x01, 0x3E, 1, 2, 3, 4, 0x03, 0xE8, 0x17};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(f, sizeof f, r));
  TEST_ASSERT_EQUAL_UINT16(6120, r.hum_p100);
  TEST_ASSERT_EQUAL_UINT8(3, r.objects);
}

static void test_variable_length_objects() {
  // texto (0x53) de 3 bytes, raw (0x54) de 2, comando (0x3B) con 2 args, luego temperatura
  const uint8_t f[] = {0x40, 0x3B, 0x02, 0x10, 0xAA, 0xBB, 0x53, 0x03, 'a', 'b', 'c',
                       0x54, 0x02, 0x01, 0x02, 0x57, 0x19};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(f, sizeof f, r));
  TEST_ASSERT_EQUAL_UINT8(4, r.objects);
  const uint8_t bad[] = {0x40, 0x53, 0x09, 'a'};  // dice 9 bytes, trae 1
  TEST_ASSERT_EQUAL(Status::Truncated, parse(bad, sizeof bad, r));
  const uint8_t nolen[] = {0x40, 0x54};  // falta el byte de longitud
  TEST_ASSERT_EQUAL(Status::Truncated, parse(nolen, sizeof nolen, r));
}

static void test_first_occurrence_wins() {
  const uint8_t f[] = {0x40, 0x02, 0xE0, 0x0A, 0x02, 0x00, 0x00};
  Reading r;
  TEST_ASSERT_EQUAL(Status::Ok, parse(f, sizeof f, r));
  TEST_ASSERT_EQUAL_INT16(2784, r.temp_c100);
}

static void test_object_lengths_from_spec() {
  TEST_ASSERT_EQUAL_INT(1, objectLength(0x00));
  TEST_ASSERT_EQUAL_INT(1, objectLength(0x01));
  TEST_ASSERT_EQUAL_INT(2, objectLength(0x02));
  TEST_ASSERT_EQUAL_INT(2, objectLength(0x03));
  TEST_ASSERT_EQUAL_INT(2, objectLength(0x0C));
  TEST_ASSERT_EQUAL_INT(3, objectLength(0x04));
  TEST_ASSERT_EQUAL_INT(4, objectLength(0xF1));
  TEST_ASSERT_EQUAL_INT(kVariableLength, objectLength(0x53));
  TEST_ASSERT_EQUAL_INT(kUnknownLength, objectLength(0x30));
  TEST_ASSERT_EQUAL_INT(kUnknownLength, objectLength(0xFF));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_pvvx_frame);
  RUN_TEST(test_negative_temperature_and_voltage);
  RUN_TEST(test_encrypted_is_rejected);
  RUN_TEST(test_wrong_version_is_rejected);
  RUN_TEST(test_trigger_flag);
  RUN_TEST(test_empty_and_info_only);
  RUN_TEST(test_truncated_keeps_previous_objects);
  RUN_TEST(test_unknown_object_stops_but_keeps_previous);
  RUN_TEST(test_skips_known_unused_objects);
  RUN_TEST(test_variable_length_objects);
  RUN_TEST(test_first_occurrence_wins);
  RUN_TEST(test_object_lengths_from_spec);
  return UNITY_END();
}
