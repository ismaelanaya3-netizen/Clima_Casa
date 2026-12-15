// watchdog.h — Watchdog de tareas (TWDT) del ESP-IDF.
//
// Si una tarea suscrita no llama a feed() dentro del plazo, el chip entra en
// pánico y se reinicia (motivo "task_wdt", visible en el siguiente arranque).
#pragma once

#include <stdint.h>

namespace cc::watchdog {

void begin(uint32_t timeout_s);
void addCurrentTask();     // suscribe la tarea que llama (p. ej. loopTask)
void removeCurrentTask();
void feed();               // llamar desde cada tarea suscrita

}  // namespace cc::watchdog
