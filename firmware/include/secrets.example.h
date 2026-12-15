// secrets.example.h — PLANTILLA. Copiar a secrets.h y completar.
//
//   cp include/secrets.example.h include/secrets.h
//
// secrets.h está en .gitignore: nunca se sube al repositorio.
#pragma once

// WiFi de la casa. El SSID se usa EXACTO, sin recortar: si el nombre de la
// red termina en espacio, el espacio va dentro de las comillas ("IA-KJ ").
// Ver docs/TROUBLESHOOTING.md.
#define SECRET_WIFI_SSID "mi-red"
#define SECRET_WIFI_PASS "mi-clave"

// Token para POST /api/config (fase 4). Cadena larga y aleatoria.
#define SECRET_API_TOKEN "cambiar-este-token"

// Apps Script Web App (fase 5): URL /exec y token compartido.
#define SECRET_APPS_SCRIPT_URL   "https://script.google.com/macros/s/XXXX/exec"
#define SECRET_APPS_SCRIPT_TOKEN "cambiar-este-token"

// Telegram (fase 5)
#define SECRET_TELEGRAM_BOT_TOKEN "123456:ABC..."
#define SECRET_TELEGRAM_CHAT_ID   "123456789"
