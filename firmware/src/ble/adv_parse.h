// adv_parse.h — Búsqueda de Service Data en un anuncio BLE crudo (lógica pura).
//
// Recorre las estructuras AD [largo][tipo][datos…] sin reservar memoria, para
// no crear objetos por cada anuncio recibido (hay decenas por segundo).
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace cc::adv {

// Busca un AD de tipo 0x16 (Service Data, UUID de 16 bits) con el UUID dado.
// Si lo encuentra, *data apunta a los bytes que siguen al UUID y *len es su
// largo. Devuelve false si no existe o si el anuncio está mal formado.
bool findServiceData16(const uint8_t* adv, size_t adv_len, uint16_t uuid, const uint8_t** data,
                       size_t* len);

}  // namespace cc::adv
