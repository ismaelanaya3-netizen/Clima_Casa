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
| Esquemático | 94 componentes y 66 redes. La netlist exportada por KiCad coincide con design.py (0 discrepancias, 0 redes de un solo pin). Es un esquemático "por etiquetas": cada pin lleva su etiqueta de red, así que es correcto eléctricamente pero no se lee como un dibujo hecho a mano |
| PCB | 76 × 66 mm, 2 capas, el 51 % del área de la v1 (110 × 90 mm). 94 footprints colocados, 0 solapes de courtyard. Los pads del PCB coinciden con la netlist (315 de 315). Tiene planos GND en las dos caras |
| Ruteo | **Sin rutear**: quedan 163 conexiones en ratsnest. No pude ejecutar Freerouting en este entorno |
| DRC (pcbnew 7) | 0 errores de clearance, 0 de courtyard y 0 de footprint. Solo quedan conexiones sin rutear, avisos de serigrafía en el borde (bornera, USB y antena sobresalen a propósito) y 7 avisos de "starved thermal" en los pads del USB-C |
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
