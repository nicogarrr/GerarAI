# Qué verifica Lean 4 al publicar una tesis

El sello cubre la **aritmética de los escenarios publicados**, no la empresa
ni la decisión de invertir. No comprueba fuentes de mercado, hipótesis,
cotizaciones, fechas ni si se ha activado una regla de invalidación. Las
reglas que se pueden representar quedan como definiciones sin afirmar que
haya una observación que las cumpla.

## Alcance del fichero v2

- Se prueban el orden bajista ≤ base ≤ alcista, la suma de pesos, las
  contribuciones y el valor esperado ponderado. Si hay precio representable,
  se calcula y verifica además la diferencia con el esperado a partir del
  precio guardado, no de un precio actual.
- Cálculo entero: los importes conservan las cuatro cifras decimales de la
  BD; el esperado admite hasta medio céntimo de diferencia. No se redondea
  cada escenario por separado.
- Los tres pesos se interpretan juntos como fracciones o, si alguno supera
  uno, porcentajes del 0 al 100. Por ejemplo, 1/49/50 significa 1 %/49 %/50 %.
  No se renormaliza. El denominador de una fracción es 10¹⁸. Un peso que no
  cabe exactamente no recibe sello. La suma es exacta salvo el error de coma
  flotante de números JSON (hasta 10⁻¹⁵, cota explícita probada en Lean).
- Un 100,08 % no es 100 %. Redondear los tres pesos a milésimas antes de
  probarlo daba falsos positivos y negativos. El esquema anterior solo se
  regenera para contrastar descargas históricas con su hash original.

## Cableado y despliegue

En producción el sello está **encendido** y la puerta **apagada**
(2026-12-16): la imagen backend lleva Lean 4.36.0 oficial podado
(binario, librerías compartidas y oleans de Init; ~604 MB medidos en
la VM ARM64, compilación de la plantilla v2 en ~0,4 s). Si no compila,
la tesis se publica sin sello. La comprobación ocurre en `apply_approval_decision` antes
de escribir `published`, no al consultar el Cerebro ni al crear un borrador.

1. `THESIS_LEAN_SEAL_ENABLED`: si el fichero compila, añade el sello a
   `valuation_basis.lean_seal`. Si no, no emite sello y deja constancia del
   motivo. Sin puerta, el fallo del compilador no impide publicar.
2. `THESIS_LEAN_GATE_ENABLED`: exige una verificación satisfactoria incluso
   sin sello visible. Bloquea también si faltan importes, pesos o compilador.
   No es adecuado para un despliegue general sin medir cobertura: existen
   tesis legítimas sin escenarios.
3. Los supuestos rivales tienen un generador y pruebas por separado. Su
   existencia no implica que se ejecuten automáticamente en producción.

La llamada de aprobación es **síncrona** con presupuesto total acotado:
`THESIS_LEAN_TIMEOUT_SECONDS` (defecto 15 s, techo duro 30 s, sonda
`--version` incluida y cacheada por binario); al vencer se publica sin
sello y el motivo queda registrado. Antes de activar nada, ejecutar los controles
en un entorno aislado con la misma arquitectura que la VM. Medir tiempos,
memoria, errores, cobertura y disponibilidad. Para no bloquear publicaciones se mantiene sin puerta; el sello es
best-effort dentro de la aprobación. Si se introduce una
cola, fijar empresa, versión y hash de entrada y no adjuntar un resultado
a otra versión o a datos que hayan cambiado. Desactivar los dos indicadores
restaura el camino habitual sin borrar los sellos existentes. Si se usa un
overlay que los fija, retirarlo también. Ver [piloto y reversión en ARM64](ops/lean-arm64.md).

## Esquema 3: pesos recuperados de la traza del motor

Diagnóstico del histórico (2026-12-16, BD de producción en solo lectura):
las 729 tesis publicadas son anteriores al 2026-12-10 y las 555
formalizables mezclaban valores y esperado del motor de valoración
(standard_dcf en 553) con probabilidades del modelo a largo plazo, así
que Σ p·valor no reproducía el esperado persistido en ninguna
(0/555 a medio céntimo; mediana |diferencia| 3,7 %, p90 10,1 %; pesos
sumando 1, escenarios ordenados y esperado dentro de [bajista, alcista]
en 555/555: no era escala ni unidades, era mezcla de modelos, la misma
del caso UBER corregida al persistir el 2026-12-15). Las probabilidades
del motor quedaron guardadas en la traza de cada corrida
(`valuation_models.calculation_trace.scenarios.<nombre>.definition.probability`)
y con ellas el esperado cuadra a medio céntimo en 554/554 (diferencia
máxima 8,1·10⁻⁵; la restante es un motor bancario sin pesos en traza).
Las otras 174 no son formalizables (163 sin escenario bajista, 13 sin
probabilidades, 2 sin esperado, con solapes).

El esquema 3 prueba exactamente los mismos teoremas que el 2, sin
relajar ninguna proposición, pero con los pesos de la traza: el fichero
lo declara en su cabecera (incluido que las probabilidades persistidas
en la tesis no son los pesos probados) y el sello guarda
`probability_source`, `valuation_model_id` y los pesos usados, con los
que la descarga y el lector regeneran los mismos bytes. Solo se usa
cuando los pesos persistidos no cuadran y una corrida de la misma
empresa y tenant, con bear/base/bull coincidentes, reproduce el
esperado a medio céntimo en la réplica exacta previa a compilar.

## Backfill de tesis ya publicadas

El sello solo se emitía al publicar, así que las tesis publicadas antes de
encenderlo no llevan insignia aunque su aritmética compile. El backfill las
sella a posteriori sin republicar ni tocar cifras, estado, versión ni
`updated_at`: solo añade `valuation_basis.lean_seal` si la prueba compila,
con el mismo payload y etiqueta que al publicar
(`app/services/thesis_lean_backfill.py`). Corre solo cuando un operador lo
lanza, en tandas acotadas e idempotentes (defecto 50, máximo 200, cursor
`--after-id`, presupuesto por tesis el de siempre: 15 s, techo 30 s), con
una transacción por tesis. Lo ya sellado se salta sin compilar. Si no
compila por la aritmética, queda sin sello y registrado en `audit_logs`
(`thesis.lean_backfill_not_sealed`, con la identidad de la evidencia), y no
se recompila mientras las cifras no cambien; si falta el compilador, la
tanda se detiene sin avanzar el cursor sobre la tesis fallida. Respeta
`THESIS_LEAN_SEAL_ENABLED`: con el sello apagado no escribe. Los fallos
registrados por el procedimiento anterior a la recuperación de pesos
(sin `backfill_version` en el audit) se reintentan una vez: saltarlos
dejaría las 555 históricas sin sellar para siempre. El parte cuenta
aparte las selladas con pesos recuperados
(`sealed_with_recovered_probabilities`, también en inventario).

```bash
cd data-engine   # en el contenedor backend, donde vive Lean 4.36.0
python scripts/backfill_thesis_lean_seals.py            # inventario, sin compilar
python scripts/backfill_thesis_lean_seals.py --apply    # sella una tanda
# repetir con el --after-id que imprime hasta que escaneadas sea 0
```

## Verificación reproducible

Lean 4.36.0 sin Mathlib. Usar una distribución oficial de Lean 4 y verificar
su checksum antes de ejecutarla. Si se configura `THESIS_LEAN_BIN`, debe
ser la ruta al ejecutable de confianza. Si se usa elan, el toolchain debe
estar preparado antes de la prueba.

```bash
cd data-engine
export THESIS_LEAN_BIN="${THESIS_LEAN_BIN:-$(command -v lean)}"
"$THESIS_LEAN_BIN" --version
python -m pytest -q -rs tests/test_thesis_lean.py tests/test_thesis_lean_seal_gate.py
```

Sin Lean se omiten las pruebas con compilador; no basta con ver una suite
verde si esas pruebas se han omitido. La matriz contrasta la elegibilidad,
la rúbrica Python de consistencia (tolerancias más amplias) y Lean real con
tesis sintéticas en SQLite, incluida la recuperación del fichero.

`GET /api/thesis/{ticker}/lean?sha256={hash}` entrega el fichero sellado de
la última versión visible solo si coincide con el hash solicitado. Sin
sello, 404; si no se puede regenerar el mismo fichero o ha cambiado el hash,
409. La ruta histórica sin parámetro sigue disponible. El hash identifica
los bytes; para repetir la prueba hay que ejecutar Lean sobre esos bytes.
