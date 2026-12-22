#!/bin/bash
# Ruteo automático de la PCB v2 con Freerouting (sin interfaz).
# Uso: scripts/autoroute.sh <freerouting.jar> [pasadas]
# Parte de la placa con el ruteo manual (route_manual.py) y la preparación
# (prep_route.py) ya aplicados. Las pistas bloqueadas se conservan.
set -e
JAR=$1
PASSES=${2:-100}
HERE=$(cd "$(dirname "$0")/.." && pwd)
PCB=$HERE/ClimaCasa_v2/ClimaCasa_v2.kicad_pcb
TMP=$(mktemp -d)
cp "$PCB" "$TMP/b.kicad_pcb"
cp "$HERE/ClimaCasa_v2/ClimaCasa_v2.kicad_pro" "$TMP/b.kicad_pro"
python3 - "$TMP" <<'EOF'
import sys, pcbnew
t = sys.argv[1]
b = pcbnew.LoadBoard(t + "/b.kicad_pcb")
assert pcbnew.ExportSpecctraDSN(b, t + "/raw.dsn")
EOF
python3 "$HERE/scripts/fixdsn.py" "$TMP/raw.dsn" "$TMP/b.dsn"
(cd "$TMP" && java -jar "$JAR" --gui.enabled=false -de b.dsn -do b.ses -mp "$PASSES" > fr.log 2>&1)
python3 "$HERE/scripts/ses_import.py" "$PCB" "$TMP/b.ses"
# pcbnew.SaveBoard reescribe el .kicad_pro: se restaura el del repo
cp "$TMP/b.kicad_pro" "$HERE/ClimaCasa_v2/ClimaCasa_v2.kicad_pro"
rm -f "$HERE"/ClimaCasa_v2/*.kicad_prl
echo "log de Freerouting: $TMP/fr.log"
