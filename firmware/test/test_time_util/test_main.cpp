// Pruebas nativas de utilidades de tiempo (UTC ↔ hora de Colombia).
#include <unity.h>

#include "net/time_util.h"

using namespace cc::timeutil;

static constexpr int32_t kCol = -5 * 3600;

void setUp() {}
void tearDown() {}

static void test_valid_epoch_threshold() {
  TEST_ASSERT_FALSE(isValidEpoch(0));
  TEST_ASSERT_FALSE(isValidEpoch(1735689599));
  TEST_ASSERT_TRUE(isValidEpoch(1735689600));  // 2025-01-01T00:00Z
}

static void test_window_start() {
  TEST_ASSERT_EQUAL_UINT32(1765684800, windowStart(1765684800, 300));
  TEST_ASSERT_EQUAL_UINT32(1765684800, windowStart(1765684800 + 299, 300));
  TEST_ASSERT_EQUAL_UINT32(1765685100, windowStart(1765684800 + 300, 300));
  TEST_ASSERT_EQUAL_UINT32(12345, windowStart(12345, 0));
}

static void test_civil_utc_and_local() {
  // 1765684800 = 2025-12-14T04:00:00Z = 2025-12-13T23:00:00-05:00
  Civil u = toCivil(1765684800, 0);
  TEST_ASSERT_EQUAL_INT16(2025, u.year);
  TEST_ASSERT_EQUAL_UINT8(12, u.month);
  TEST_ASSERT_EQUAL_UINT8(14, u.day);
  TEST_ASSERT_EQUAL_UINT8(4, u.hour);
  Civil l = toCivil(1765684800, kCol);
  TEST_ASSERT_EQUAL_UINT8(13, l.day);
  TEST_ASSERT_EQUAL_UINT8(23, l.hour);
}

static void test_leap_day_and_year_end() {
  Civil c = toCivil(951782400, 0);  // 2000-02-29T00:00Z
  TEST_ASSERT_EQUAL_INT16(2000, c.year);
  TEST_ASSERT_EQUAL_UINT8(2, c.month);
  TEST_ASSERT_EQUAL_UINT8(29, c.day);
  c = toCivil(1798761599, 0);  // 2026-12-31T23:59:59Z
  TEST_ASSERT_EQUAL_UINT8(23, c.hour);
  TEST_ASSERT_EQUAL_UINT8(59, c.minute);
  TEST_ASSERT_EQUAL_UINT8(59, c.second);
  c = toCivil(4102444800, 0);  // 2100-01-01 (2100 no es bisiesto)
  TEST_ASSERT_EQUAL_INT16(2100, c.year);
  TEST_ASSERT_EQUAL_UINT8(1, c.month);
  TEST_ASSERT_EQUAL_UINT8(1, c.day);
}

static void test_yyyymmdd() {
  TEST_ASSERT_EQUAL_UINT32(20251214, yyyymmdd(1765684800, 0));
  TEST_ASSERT_EQUAL_UINT32(20251213, yyyymmdd(1765684800, kCol));
  TEST_ASSERT_EQUAL_UINT32(20241231, yyyymmdd(1735689600, kCol));
}

static void test_format_iso() {
  char buf[32];
  TEST_ASSERT_EQUAL_UINT32(25, formatIso(buf, sizeof buf, 1765684800, kCol));
  TEST_ASSERT_EQUAL_STRING("2025-12-13T23:00:00-05:00", buf);
  TEST_ASSERT_EQUAL_UINT32(20, formatIso(buf, sizeof buf, 1765684800, 0));
  TEST_ASSERT_EQUAL_STRING("2025-12-14T04:00:00Z", buf);
  TEST_ASSERT_EQUAL_UINT32(0, formatIso(buf, 10, 1765684800, 0));  // buffer corto
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_valid_epoch_threshold);
  RUN_TEST(test_window_start);
  RUN_TEST(test_civil_utc_and_local);
  RUN_TEST(test_leap_day_and_year_end);
  RUN_TEST(test_yyyymmdd);
  RUN_TEST(test_format_iso);
  return UNITY_END();
}
