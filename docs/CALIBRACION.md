# Calibración

Cada canal tiene un **offset** de temperatura y, los BLE, uno de humedad:
`valor mostrado = valor del sensor + offset`. Se editan en el dashboard
(**Configuración**, con token) o con `POST /api/config`, y se guardan en `/config.json`.

## Procedimiento

1. **Juntos 24 h.** Todos los sensores BLE y, si se puede, las dos PT100, en el mismo
   lugar: un cuarto interior sin sol directo ni corrientes, lejos de equipos que
   calienten. Pon al lado una **referencia**, p. ej. un multímetro con termocupla, una
   PT100 de referencia o un termohigrómetro calibrado.
2. **Registro.** Anota la referencia cada hora (o usa su registro si tiene). El gateway
   guarda cada 5 min: descarga `/api/history?step=3600` del mismo periodo.
3. **Offset.** Para cada canal, promedia la diferencia sobre las horas estables
   (descarta la primera hora y cualquier transitorio):

   ```
   offset = promedio(referencia − sensor)
   ```

   Redondea a 0,1 °C y 1 % de humedad.
4. **Aplicar.** Escríbelo en Configuración → Offset T / Offset H → Guardar.
5. **Verificar.** Deja todo junto 24 h más y confirma que los canales quedan dentro de
   ±0,2 °C de la referencia (las PT100) y ±0,5 °C / ±3 % (los LYWSD03MMC).

## Notas

- El offset se aplica desde el momento en que se guarda. El historial anterior no se
  reescribe, porque cada registro guarda el valor ya calibrado.
- **PT100:** mira también el `raw` y la resistencia (ver TROUBLESHOOTING → Rref). Un
  error grande y proporcional a la temperatura apunta a Rref, no a un offset.
- Hoy las dos PT100 difieren ~1,1 °C estando juntas: es el primer candidato a offset
  (el procedimiento dice cuál de las dos se acerca más a la referencia).
