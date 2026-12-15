// secrets_resolve.h — Incluir ESTE archivo (no secrets.h directamente).
//
// Si existe secrets.h se usa; si no, se compila con la plantilla y un aviso,
// para que el proyecto compile en CI o en una máquina nueva.
#pragma once

#if __has_include("secrets.h")
#include "secrets.h"
#define CC_SECRETS_ARE_PLACEHOLDERS 0
#else
#warning "No existe include/secrets.h: se usa secrets.example.h (valores de ejemplo)"
#include "secrets.example.h"
#define CC_SECRETS_ARE_PLACEHOLDERS 1
#endif
