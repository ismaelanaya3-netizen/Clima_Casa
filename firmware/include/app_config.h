// app_config.h — Constantes por defecto del firmware.
//
// Lo que el usuario puede cambiar en caliente (nombres, offsets, umbrales,
// MACs) vivirá en /config.json en LittleFS; aquí van los valores por defecto
// y los parámetros de compilación.
#pragma once

#include <stdint.h>

#define FW_NAME    "clima-casa"
#define FW_VERSION "0.2.0"

namespace cfg {

// ---------------------------------------------------------------------------
// Canales
// ---------------------------------------------------------------------------
constexpr uint8_t kBleChannels = 7;  // hab_bebe … cocina (LYWSD03MMC + pvvx)
constexpr uint8_t kRtdChannels = 2;  // rtd_culata, rtd_exterior (PT100)
constexpr uint8_t kChannels    = kBleChannels + kRtdChannels;

// Canal de referencia para "¿Ventilar ahora?" y delta_ext en /api/latest.
constexpr const char* kExteriorChannelId = "rtd_exterior";

// ---------------------------------------------------------------------------
// BLE
// ---------------------------------------------------------------------------
constexpr uint16_t kBleScanIntervalMs = 100;  // escaneo pasivo continuo:
constexpr uint16_t kBleScanWindowMs   = 30;   // 30 de cada 100 ms, convive con WiFi
constexpr uint8_t  kMaxTrackedSensors = 24;   // asignados + vecinos BTHome
// Un canal sin datos por más de este tiempo se marca "ok": false (y es el
// umbral de la alerta "sensor sin datos" de la fase 5).
constexpr uint32_t kSensorStaleS = 15 * 60;

// ---------------------------------------------------------------------------
// RTD (PT100 + MAX31865). Se leen por sondeo (DRDY no llega al ESP32) en modo
// "one-shot": se enciende el bias solo durante la medición para no calentar
// la sonda.
// ---------------------------------------------------------------------------
constexpr float    kRtdRefOhms     = 430.0f;  // Rref 430 Ω 0,1 % (nota del esquemático)
constexpr float    kRtdR0Ohms      = 100.0f;  // PT100
constexpr uint8_t  kRtdWires       = 3;       // jumpers en "3" y "2/3 wire" cerrado
constexpr bool     kRtdFilter50Hz  = false;   // red de Colombia: 60 Hz
constexpr uint32_t kRtdSpiHz       = 400000;  // lento: flancos por diodos + pull-ups
constexpr uint32_t kRtdReadEveryMs = 30000;
constexpr uint32_t kRtdBiasSettleMs = 10;     // bias encendido antes de convertir
constexpr uint32_t kRtdConversionMs = 65;     // one-shot: 52 ms (60 Hz) / 62,5 ms (50 Hz)
// Rango plausible: fuera de él la lectura se descarta (sonda abierta o en corto).
constexpr float    kRtdMinValidC = -40.0f;
constexpr float    kRtdMaxValidC = 125.0f;

// ---------------------------------------------------------------------------
// Tiempo (guardar SIEMPRE en UTC; la zona solo se usa para mostrar)
// ---------------------------------------------------------------------------
// Colombia: UTC-5 sin horario de verano. POSIX: nombre "COT", desfase 5 h
// al oeste de UTC.
constexpr const char* kTimezone   = "COT5";
constexpr int32_t     kUtcOffsetS = -5 * 3600;  // para formatear sin TZ (pruebas)
constexpr const char* kNtpServer1 = "pool.ntp.org";
constexpr const char* kNtpServer2 = "time.google.com";
constexpr const char* kNtpServer3 = "time.cloudflare.com";
constexpr uint32_t kNtpResyncMs   = 6UL * 3600UL * 1000UL;  // cada 6 h
// Cualquier hora anterior a esta se considera "sin hora válida".
// 2025-01-01T00:00:00Z
constexpr uint32_t kTimeValidAfterEpoch = 1735689600UL;

// Ventana de agregación (fase 3), alineada al reloj :00, :05, …
constexpr uint32_t kWindowS = 300;

// ---------------------------------------------------------------------------
// WiFi
// ---------------------------------------------------------------------------
constexpr const char* kHostname        = "clima-casa";
constexpr uint32_t kWifiConnectTimeoutMs = 20000;   // intento individual
constexpr uint32_t kWifiBackoffMinMs     = 5000;    // primer reintento
constexpr uint32_t kWifiBackoffMaxMs     = 300000;  // tope: 5 min

// ---------------------------------------------------------------------------
// Robustez
// ---------------------------------------------------------------------------
constexpr uint32_t kWdtTimeoutS = 30;  // watchdog de tareas

// Heap: si el libre baja de kHeapCriticalBytes durante kHeapCriticalChecks
// comprobaciones seguidas, se registra y se reinicia de forma controlada.
constexpr uint32_t kHeapCheckMs        = 5000;
constexpr uint32_t kHeapWarnBytes      = 30 * 1024;
constexpr uint32_t kHeapCriticalBytes  = 16 * 1024;
constexpr uint8_t  kHeapCriticalChecks = 6;  // 30 s seguidos

constexpr uint32_t kStatusLogMs = 60000;  // línea de estado periódica por serial

// ---------------------------------------------------------------------------
// Logs
// ---------------------------------------------------------------------------
constexpr uint8_t kLogRingEntries = 32;   // últimos eventos visibles en /api/status
constexpr uint8_t kLogMsgLen      = 96;   // bytes por mensaje (con terminador)

// Nivel mínimo que se imprime por serial y entra al anillo.
// 0=ERROR 1=WARN 2=INFO 3=DEBUG
#ifndef CC_LOG_LEVEL
#define CC_LOG_LEVEL 2
#endif

}  // namespace cfg
