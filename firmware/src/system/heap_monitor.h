// heap_monitor.h — Vigilancia del heap.
//
// Registra el libre, el mínimo histórico y el bloque contiguo más grande. Si el
// libre se queda bajo cfg::kHeapCriticalBytes durante cfg::kHeapCriticalChecks
// comprobaciones seguidas, reinicia de forma controlada (motivo "heap_low").
#pragma once

#include <stdint.h>

namespace cc::heap {

struct Stats {
  uint32_t free_bytes;
  uint32_t min_free_bytes;  // mínimo desde el arranque
  uint32_t largest_block;   // mayor bloque contiguo (fragmentación)
};

Stats stats();
void tick(uint32_t now_ms);  // llamar en cada vuelta del loop

}  // namespace cc::heap
