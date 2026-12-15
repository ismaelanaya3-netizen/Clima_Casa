// Pruebas nativas del anillo de logs.
#include <string.h>
#include <unity.h>

#include "system/log_ring.h"

using cc::LogLevel;
using cc::LogRing;

static LogRing ring;

void setUp() { ring.clear(); }
void tearDown() {}

static void test_empty() {
  TEST_ASSERT_EQUAL_UINT32(0, ring.size());
  TEST_ASSERT_EQUAL_UINT32(cfg::kLogRingEntries, ring.capacity());
}

static void test_order_before_full() {
  ring.push(1, 0, LogLevel::Info, "a");
  ring.push(2, 0, LogLevel::Warn, "b");
  TEST_ASSERT_EQUAL_UINT32(2, ring.size());
  TEST_ASSERT_EQUAL_STRING("a", ring.at(0).msg);
  TEST_ASSERT_EQUAL_STRING("b", ring.at(1).msg);
  TEST_ASSERT_EQUAL(LogLevel::Warn, ring.at(1).level);
}

static void test_wraps_keeping_newest() {
  char msg[16];
  const size_t n = ring.capacity() + 5;
  for (size_t i = 0; i < n; ++i) {
    snprintf(msg, sizeof msg, "m%u", static_cast<unsigned>(i));
    ring.push(static_cast<uint32_t>(i), 0, LogLevel::Info, msg);
  }
  TEST_ASSERT_EQUAL_UINT32(ring.capacity(), ring.size());
  TEST_ASSERT_EQUAL_STRING("m5", ring.at(0).msg);  // los 5 primeros se perdieron
  snprintf(msg, sizeof msg, "m%u", static_cast<unsigned>(n - 1));
  TEST_ASSERT_EQUAL_STRING(msg, ring.at(ring.size() - 1).msg);
  TEST_ASSERT_EQUAL_UINT32(5, ring.at(0).uptime_s);
}

static void test_truncates_long_message() {
  char big[300];
  memset(big, 'x', sizeof big - 1);
  big[sizeof big - 1] = '\0';
  ring.push(0, 0, LogLevel::Error, big);
  TEST_ASSERT_EQUAL_UINT32(cfg::kLogMsgLen - 1, strlen(ring.at(0).msg));
}

static void test_null_message() {
  ring.push(0, 0, LogLevel::Debug, nullptr);
  TEST_ASSERT_EQUAL_STRING("", ring.at(0).msg);
}

static void test_level_names() {
  TEST_ASSERT_EQUAL_STRING("E", cc::logLevelName(LogLevel::Error));
  TEST_ASSERT_EQUAL_STRING("D", cc::logLevelName(LogLevel::Debug));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_empty);
  RUN_TEST(test_order_before_full);
  RUN_TEST(test_wraps_keeping_newest);
  RUN_TEST(test_truncates_long_message);
  RUN_TEST(test_null_message);
  RUN_TEST(test_level_names);
  return UNITY_END();
}
