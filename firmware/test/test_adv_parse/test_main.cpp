// Pruebas nativas de la búsqueda de Service Data en anuncios crudos.
#include <unity.h>

#include "ble/adv_parse.h"

using cc::adv::findServiceData16;

void setUp() {}
void tearDown() {}

// Flags + Service Data FCD2 (pvvx BTHome) + nombre.
static const uint8_t kAdv[] = {
    0x02, 0x01, 0x06,                                          // flags
    0x0E, 0x16, 0xD2, 0xFC, 0x40, 0x00, 0xA5, 0x01, 0x5C,      // service data…
    0x02, 0xE0, 0x0A, 0x03, 0xE8, 0x17,                        // …(13 B tras el tipo)
    0x05, 0x09, 'A', 'T', 'C', '1',                            // nombre
};

static void test_finds_bthome() {
  const uint8_t* d = nullptr;
  size_t n = 0;
  TEST_ASSERT_TRUE(findServiceData16(kAdv, sizeof kAdv, 0xFCD2, &d, &n));
  TEST_ASSERT_EQUAL_UINT32(11, n);
  TEST_ASSERT_EQUAL_HEX8(0x40, d[0]);
  TEST_ASSERT_EQUAL_HEX8(0x17, d[10]);
}

static void test_other_uuid_not_found() {
  const uint8_t* d = nullptr;
  size_t n = 0;
  TEST_ASSERT_FALSE(findServiceData16(kAdv, sizeof kAdv, 0x181A, &d, &n));
}

static void test_malformed_length() {
  const uint8_t bad[] = {0x02, 0x01, 0x06, 0x0E, 0x16, 0xD2, 0xFC, 0x40};  // AD cortado
  const uint8_t* d = nullptr;
  size_t n = 0;
  TEST_ASSERT_FALSE(findServiceData16(bad, sizeof bad, 0xFCD2, &d, &n));
  const uint8_t zero[] = {0x00, 0x03, 0x16, 0xD2, 0xFC};
  TEST_ASSERT_FALSE(findServiceData16(zero, sizeof zero, 0xFCD2, &d, &n));
  TEST_ASSERT_FALSE(findServiceData16(nullptr, 0, 0xFCD2, &d, &n));
}

static void test_uuid_only_gives_empty_payload() {
  const uint8_t a[] = {0x03, 0x16, 0xD2, 0xFC};
  const uint8_t* d = nullptr;
  size_t n = 99;
  TEST_ASSERT_TRUE(findServiceData16(a, sizeof a, 0xFCD2, &d, &n));
  TEST_ASSERT_EQUAL_UINT32(0, n);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_finds_bthome);
  RUN_TEST(test_other_uuid_not_found);
  RUN_TEST(test_malformed_length);
  RUN_TEST(test_uuid_only_gives_empty_payload);
  return UNITY_END();
}
