# secrets_example.py — PLANTILLA. Copiar a device/secrets.py y completar.
# secrets.py está en .gitignore; tools/deploy.py lo sube si existe.
#
# El SSID se usa EXACTO, sin recortar. La red de la casa termina en espacio:
#   WIFI_SSID = "IA-KJ "   ← el espacio final es parte del nombre

WIFI_SSID = "mi-red"
WIFI_PASS = "mi-clave"

# Token para POST /api/config (fase 4).
API_TOKEN = "cambiar-este-token"

# Apps Script Web App (fase 5).
APPS_SCRIPT_URL = "https://script.google.com/macros/s/XXXX/exec"
APPS_SCRIPT_TOKEN = "cambiar-este-token"

# Telegram (fase 5).
TELEGRAM_BOT_TOKEN = "123456:ABC..."
TELEGRAM_CHAT_ID = "123456789"
