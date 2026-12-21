# Clima Casa — PCB v2 (KiCad)

Proyecto hecho para KiCad 7.0 (también abre en 8 y 9, que lo convierten al guardar).

## Contenido

- `ClimaCasa_v2/`: proyecto de KiCad (.kicad_pro, .kicad_sch, .kicad_pcb). Incluye también:
  - `ClimaCasa_v2.dsn`: exportación para Freerouting, con la clase Power ya asignada.
  - `drc_report.txt`: informe de DRC.
- `ClimaCasa_v2_esquematico.pdf` y `ClimaCasa_v2_colocacion.png`: vistas rápidas del esquemático y de la colocación.
- `fabricacion/`: BOM y CPL en formato JLCPCB.
- `PINES_Y_CAMBIOS_FIRMWARE.md`: mapa de pines v2 y cambios para el firmware.
- `scripts/`: generadores en Python. `design.py` es la fuente única de partes y redes.

## Estado

| Elemento | Estado |
|---|---|
| Esquemático | 98 componentes y 66 redes. La netlist exportada por KiCad coincide con design.py (0 discrepancias, 0 redes de un solo pin). Es un esquemático "por etiquetas": cada pin lleva su etiqueta de red, así que es correcto eléctricamente pero no se lee como un dibujo hecho a mano |
| PCB | 76 × 66 mm, 2 capas, el 51 % del área de la v1 (110 × 90 mm). 98 footprints colocados, 0 solapes de courtyard. Los pads del PCB coinciden con la netlist. Tiene planos GND en las dos caras |
| Ruteo | **Sin rutear**: quedan 170 conexiones en ratsnest. No pude ejecutar Freerouting en este entorno |
| DRC (pcbnew 7) | Ver «Revisión de arranque» abajo: con las reglas del proyecto cargadas aparecen 43 de clearance que ya estaban. Antes figuraban 0 errores de clearance, 0 de courtyard y 0 de footprint. Solo quedan conexiones sin rutear, avisos de serigrafía en el borde (bornera, USB y antena sobresalen a propósito) y 7 avisos de "starved thermal" en los pads del USB-C |
| ERC | No se ejecutó, porque kicad-cli 7 no tiene ERC. Hay que correrlo en KiCad: Inspeccionar → ERC |
| Reglas | Las de JLCPCB estándar. Clase Default: pista de 0,3 mm, clearance de 0,15 mm y vía de 0,7/0,35 mm. Clase Power: pista de 0,6 mm y vía de 0,9/0,45 mm |

## Cómo terminar el ruteo

1. Abre `ClimaCasa_v2.kicad_pro` y revisa la colocación. Lo más importante:
   - El buck (U4, L1, C11, C12) tiene que quedar compacto, con el lazo de SW lo más corto posible.
   - C1 y C2 van pegados a los pines 3V3 del módulo.
   - Los agujeros H3 y H4 quedaron en el centro de la zona de potencia. Muévelos si estorban.
2. Ruta a mano primero las redes críticas:
   - El lazo del buck: SW, el condensador de BST y el retorno a GND.
   - USB_DP/USB_DN como par corto.
   - El nodo VIN.
3. Para el resto, usa Freerouting:
   - Opción A: el plugin de Freerouting desde el Plugin and Content Manager.
   - Opción B: `java -jar freerouting.jar -de ClimaCasa_v2.dsn -do ClimaCasa_v2.ses` e importar el .ses con Archivo → Importar → Specctra Session.
4. Pulsa B para rellenar las zonas y luego corre ERC y DRC. Por último, genera los Gerbers.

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
| DRDY1/DRDY2 (IO34/IO35, sin pull-up interno) | **Agregados R33 y R43**, 10 kΩ a 3V3. El tipo de salida del DRDY del MAX31865 está **pendiente de confirmar en la hoja de datos** (el símbolo de KiCad lo marca como salida push-pull); el pull-up sirve en los dos casos |
| 3V3 | ~266 µF en +3V3 y ~110 µF en +5 V detrás de D5: la corriente de arranque del USB supera la de 10 µF de la norma. Ver la cuenta en la conversación; sin cambios hasta aprobarla |

Las piezas nuevas se agregaron con `scripts/add_parts.py`, sin mover ninguna huella: cada una va al hueco libre más cercano (sin courtyards ni serigrafía ajenos). Después: `verify_net.py` con 0 discrepancias, 0 solapes y, comparando con las mismas reglas, ningún error de DRC nuevo (solo +7 conexiones por rutear).

**Clearance que ya estaba (43):** la clase Power (0,25 mm) cae sobre los pads de paso fino de GND y +3V3 en U3 (QFN de 0,5 mm), U6/U7 (SSOP de 0,65 mm) y J1 (USB-C). Hace falta una regla propia, por ejemplo clearance de 0,15 mm para la clase Power en esas huellas, o dejar Power solo para las pistas.

**Medición recomendada** (osciloscopio, dos canales): TP3 (+3V3) y TP8 (EN) al conectar el USB, disparando en 3V3. EN debe subir solo con 3V3 ya estable por encima de 3,0 V y después del retardo del supervisor.
