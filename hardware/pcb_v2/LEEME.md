# Clima Casa — PCB v2 (KiCad)

Proyecto hecho para KiCad 7.0 (también abre en 8 y 9, que lo convierten al guardar).

## Contenido

- `ClimaCasa_v2/`: proyecto de KiCad (.kicad_pro, .kicad_sch, .kicad_pcb). Incluye también:
  - `ClimaCasa_v2.dsn`: exportación para Freerouting de la placa terminada.
  - `drc_report.txt`: informe de DRC.
- `ClimaCasa_v2_esquematico.pdf` y `ClimaCasa_v2_colocacion.png`: vistas rápidas del esquemático y de la colocación.
- `ClimaCasa_v2_FCu.png` y `ClimaCasa_v2_BCu.png`: cobre de cada cara con los planos rellenos (render de KiCad, vista desde arriba).
- `fabricacion/`: BOM y CPL en formato JLCPCB, `gerbers/` y `ClimaCasa_v2_gerbers_JLCPCB.zip` (Gerbers + taladros).
- `PINES_Y_CAMBIOS_FIRMWARE.md`: mapa de pines v2 y cambios para el firmware.
- `scripts/`: generadores en Python. `design.py` es la fuente única de partes y redes.

## Estado

| Elemento | Estado |
|---|---|
| Esquemático | 96 componentes y 66 redes. La netlist exportada por KiCad coincide con design.py (0 discrepancias, 0 redes de un solo pin). Es un esquemático "por etiquetas": cada pin lleva su etiqueta de red, así que es correcto eléctricamente pero no se lee como un dibujo hecho a mano |
| PCB | 76 × 66 mm, 2 capas, 1,6 mm. 95 footprints (H3 quitado), 0 solapes de courtyard. Los pads coinciden con design.py |
| Ruteo | **Completo**. A mano: buck, VIN, USB (`route_manual.py`) y fanout de U3/U6/U7 (`prep_route.py`); el resto con Freerouting 2.0.1 |
| Planos GND | En F.Cu y B.Cu, cosidos con vías en el perímetro (~3,5 mm), en el borde superior junto a la antena (~2 mm, fuera de la zona de exclusión) y en cada isla; ~110 vías de cosido. En B.Cu solo quedan astillas sueltas de ≤ 9 mm² (entre pistas paralelas, sin vía posible), que el relleno elimina |
| DRC (pcbnew 7) | **0 errores y 0 sin rutear.** Quedan 27 avisos: 24 de serigrafía en el borde (borneras, USB y antena sobresalen a propósito), C7 y J3 de serigrafía, y U1 distinto de la librería (taladro y conexión del EP, a propósito) |
| ERC | No se ejecutó, porque kicad-cli 7 no tiene ERC. Hay que correrlo en KiCad: Inspeccionar → ERC |
| Reglas | JLCPCB estándar. Clases: Default 0,25 mm / clearance 0,15 / vía 0,6/0,3; Power (GND, +3V3, +5V, 5V_BUCK, SW, VBUS) 0,5 mm / 0,25 / vía 0,8/0,4; VIN (VIN, VIN_F, VIN_RAW) 0,8 mm / 0,25 / vía 0,9/0,45. +3V3 baja a 0,25–0,4 mm solo en tramos fijos junto a pads finos (U3, U6, U7). Taladro mínimo 0,3 mm |

## Ruteo y cierre (reproducible)

Desde la placa con la colocación (`route_manual.py` ya aplicado):

1. `python3 scripts/prep_route.py ClimaCasa_v2/ClimaCasa_v2.kicad_pcb`: quita H3; conexión sólida al plano (sin alivio térmico) del EP del ESP32 (pad 39, con sus 12 vías a 0,3 mm, como pide Espressif), U3, J1, U5, U8, U9, C2, C50 y R13 (alivios con una sola rama → «starved thermal»); fanout fijo de U3, U6/U7 y la GND de C32/R8; área sin pistas en B.Cu bajo U6 (plano continuo bajo el MAX31865).
2. `scripts/autoroute.sh <freerouting.jar>`: exporta el DSN, `fixdsn.py` fija las clases (Freerouting no adelgaza la potencia) y el contorno de ruteo, corre Freerouting sin interfaz y `ses_import.py` importa el resultado conservando lo bloqueado.
3. `python3 scripts/finish_pcb.py ClimaCasa_v2/ClimaCasa_v2.kicad_pcb`: limpia sobras de Freerouting, pone las vías de cosido (perímetro, antena, islas de las dos caras, bolsillos) y rellena.
4. `python3 scripts/fab_export.py`: Gerbers, taladros (PTH y NPTH aparte, mm), zip, CPL y comprobación de la BOM.

`pcbnew.SaveBoard` reescribe el `.kicad_pro`: tras cada paso, restaurarlo desde git si cambió.

**USB:** DP/DN van a 0,25 mm, cortos y paralelos (~25 mm). En 1,6 mm de FR-4 los 90 Ω diferenciales no se pueden lograr en 2 capas sin pistas de ~0,15 mm muy juntas; a 12 Mb/s (USB full speed) con este largo no importa.

## Fabricación (JLCPCB)

- Subir `fabricacion/ClimaCasa_v2_gerbers_JLCPCB.zip`: 2 capas, 1,6 mm, FR-4. Taladros: 0,3 / 0,4 / 0,45 / 0,6 / 1,2 mm PTH y 0,65 / 3,2 mm NPTH.
- Montaje: `BOM_ClimaCasa_v2_JLCPCB.csv` y `CPL_ClimaCasa_v2_JLCPCB.csv` (Mid X/Y desde la esquina inferior izquierda del borde; rotación de KiCad).

## LCSC

Los códigos que aparecen en la BOM sin la marca "por verificar" son de piezas básicas muy comunes. Aun así, confírmalos en jlcpcb.com/parts antes de pedir. Todos los "por verificar" hay que buscarlos: no los inventé.

En la CPL, las rotaciones salen de KiCad. JLCPCB suele necesitar correcciones en los SOT-23, SOT-223, SOIC, SSOP y en el USB-C. Revísalas en la vista previa de montaje que ofrecen.

## Revisión de arranque (2026-12-21)

Revisión de EN, auto-reset, pines de arranque y 3V3, a raíz de un arranque fallido de la v1 al conectar el USB.

| Punto | Resultado |
|---|---|
| EN | R1 10 kΩ + C4 1 µF (τ = 10 ms) + SW1 + Q1. **Agregado U10** (MCP120T-300I/TT): supervisor de 2,93 V, drenaje abierto, activo en bajo, en paralelo sobre EN. Mantiene el reset mientras 3V3 no esté estable y resetea si cae. Confirmar umbral, retardo (≥ 100 ms) y código LCSC |
| Auto-reset | NPN cruzados como en la DevKitC (Q1: DTR→base, RTS→emisor, EN→colector; Q2 al revés con IO0). DTR = RTS no hace nada |
| CP2102N | Alimentado desde +3V3; VBUS por divisor de 22,1 k y 47,5 k; RST con 1 kΩ. Ya no se alimenta a medias por TX0 como en la v1 |
| GPIO0 | R2 10 kΩ a 3V3 + SW2 + Q2 |
| Pines de arranque | RTD1_CS en IO25 y RTD2_CS en IO26; IO12, IO15 e IO5 libres; LED en IO2 (lo deja en bajo). Lo esperado es `strap=0x13` (firmware ≥ 0.7.9) y se flashea sin puente |
| IO4 (DE/RE del RS485, también pin de arranque) | **Agregado R13**, 10 kΩ a GND: SP3485 en recepción durante el reset |
| DRDY1/DRDY2 (IO34/IO35, sin pull-up interno) | La hoja de datos del MAX31865 dice «Active-Low Push-Pull Data-Ready Output»: no necesita pull-up. R33 y R43 se agregaron y después **se quitaron** |
| 3V3 | Antes: ~266 µF en +3V3 y ~110 µF en +5 V detrás de D5 (≈ 1,37 mC al conectar el USB, unas 27 veces la carga de 10 µF × 5 V de la norma). **C3: 220 µF → 100 µF de polímero** y **C13: 100 µF → 22 µF**: queda ≈ 144 µF en +3V3 y ≈ 32 µF en +5 V (≈ 0,62 mC). Con un pico de WiFi de 0,5 A durante ~20 µs, la caída en +3V3 es ≈ 0,08 V, lejos de los 2,93 V de U10. Si quedaran solo 22 µF + 100 nF, la caída sería ≈ 0,36 V, justo en el umbral de U10. **C15 queda en 22 µF**: no se pudo abrir la hoja de datos del AP7361C para confirmar la capacidad mínima de salida. Sin soft-start por ahora: la carga sigue unas 12 veces por encima de la norma |

Las piezas nuevas (U10, R13) se agregaron con `scripts/add_parts.py`, sin mover ninguna huella: cada una va al hueco libre más cercano (sin courtyards ni serigrafía ajenos). Después: `verify_net.py` con 0 discrepancias, 0 solapes y ningún error de DRC nuevo.

**Clearance (43 errores que ya estaban, corregidos):** la clase Power (0,25 mm) no cabe entre los pads de paso fino de GND, +3V3 y VBUS en U3 (QFN de 0,5 mm), U6/U7 (SSOP de 0,65 mm) y J1 (USB-C). `ClimaCasa_v2.kicad_dru` baja a 0,15 mm (la clase Default) solo lo que toca a un pad dentro del courtyard de esas cuatro huellas. Usa `insideCourtyard()`, porque en KiCad 7 `Parent.Reference` no funciona, y no hay pads de otras huellas dentro de esos courtyards. El resto de la clase Power sigue en 0,25 mm. DRC: 0 errores de clearance.

**Medición recomendada** (osciloscopio, dos canales): TP3 (+3V3) y TP8 (EN) al conectar el USB, disparando en 3V3. EN debe subir solo con 3V3 ya estable por encima de 3,0 V y después del retardo del supervisor.
