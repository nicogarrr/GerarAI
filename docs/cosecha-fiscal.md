# Cosecha fiscal de fin de año (escaneo de minusvalías latentes)

> **Borrador, no asesoramiento fiscal.** Este informe lista candidatos
> ordenados por minusvalía latente y estima el ahorro como una banda. No
> ejecuta nada, no recomienda vender y no sustituye a un asesor fiscal.
> Revisa las cifras antes de operar. Coherente con el disclaimer del
> [README](../README.md#disclaimer): «Tax reports are drafts that must be
> reviewed before filing».

## Qué resuelve

La fiscalidad de GerarAI era retrospectiva o puntual: el informe fiscal
compensa pérdidas dentro de un ejercicio ya cerrado y el simulador del chat
valora una sola venta hipotética. En noviembre–diciembre un inversor español
necesita lo contrario: un escaneo proactivo de toda la cartera que diga
«estas posiciones tienen minusvalía latente; venderlas compensaría Y € de
ganancias realizadas este año y te ahorraría entre X € y Z €, y no puedes
recomprar hasta tal fecha».

Fase 1: informe de candidatos, visible en noviembre–diciembre o bajo demanda
(`GET /api/taxes/harvest/{ejercicio}?force=true`, página `/taxes/cosecha`).
Solo lectura: no vende, no programa ventas, no recomienda vender.

## Método (determinista, sin LLM)

1. **Posiciones abiertas** (`quantity > 0`) valoradas a la última cotización
   guardada; si no hay cotización, al precio guardado de la posición. Sin
   precio, o con valoración en suspenso, la posición va a `sin_datos`.
2. **Venta hipotética de TODA la posición hoy**, con lotes FIFO
   (`sale_simulation.simulate_fifo_sale`): las ventas ya hechas consumen
   los lotes más antiguos antes de simular la nueva. Coste en euros con el
   criterio DGT V0152-26 (ganancia en la divisa del valor al cambio de la
   fecha de venta). Sin lotes que concilien con la posición o sin tipo de
   cambio reciente (máx. 7 días, mismo criterio que el informe fiscal),
   `sin_datos`: nunca se inventa un precio, un coste ni un tipo.
3. **Regla de los dos meses (art. 33.5.f LIRPF)**: la pérdida bloqueada se
   calcula con los lotes que quedan TRAS la venta FIFO, no con la posición
   actual. Al vender toda la posición no queda nada en cartera y una compra
   previa no bloquea la pérdida; lo que la invalidaría es recomprar valores
   homogéneos en los dos meses posteriores. Por eso cada candidato lleva
   `repurchase_deadline` (fecha de venta + 2 meses) y la advertencia
   explícita.
4. **Ganancia realizada compensable**: plusvalías netas computables del
   ejercicio (informe fiscal) menos las pérdidas pendientes de ejercicios
   anteriores ya aplicadas (`build_loss_compensation`, 4 años, art. 49.1.b).
   Si el ejercicio ya es neto en pérdidas, la cosecha no ahorra este año:
   la pérdida se sumaría al arrastre.
5. **Ahorro estimado = banda, nunca cifra exacta.** El ahorro es
   `compensado × tipo marginal`, y el tipo marginal depende del resto de la
   base del ahorro, que GerarAI no conoce. Se devuelve la banda entre el
   tipo mínimo y el máximo de la escala del ahorro vigente del ejercicio,
   con la etiqueta «hasta ~Z €». Solo compensa ganancias realizadas: la
   pérdida también podría compensar hasta el 25 % de los rendimientos del
   capital mobiliario (art. 49.1 LIRPF), no incluido en la banda y avisado
   en la respuesta.
6. **Divisa base distinta de EUR**: hay candidatos con minusvalía en euros,
   pero SIN escenario fiscal (mismo criterio que la proyección de
   dividendos).

## Base legal citada

- **Art. 33.5.f LIRPF** (Ley 35/2006): no se computan las pérdidas por
  transmisión de valores admitidos a negociación cuando se hubieran
  adquirido valores homogéneos en los dos meses anteriores o posteriores a
  la transmisión. Texto:
  <https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a33-5-f>
- **Art. 37.2 LIRPF**: en valores homogéneos se entiende transmitido lo
  adquirido en primer lugar (FIFO).
  <https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a37-2>
- **Art. 49.1 LIRPF**: integración de la base del ahorro; la pérdida
  patrimonial solo compensa rendimientos del capital mobiliario hasta el
  25 %; el saldo negativo se arrastra a los 4 ejercicios siguientes.
  <https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a49-1>
- **Escala del ahorro vigente**: Orden HAC/277/2026 (Renta 2025),
  19 % / 21 % / 23 % / 27 % / 30 %; la banda del ahorro usa los tipos
  mínimo y máximo de la escala del ejercicio (`tax_irpf_filing.savings_bands`).
  <https://www.boe.es/buscar/doc.php?id=BOE-A-2026-5483>
- **Criterio FX DGT V0152-26**: ganancia en la divisa del valor convertida
  a euros al cambio de la fecha de venta (mismo criterio que el informe
  fiscal y el simulador del chat).
- Procedimiento de recompra (proporcionalidad y FIFO): Manual AEAT Renta
  2025, cap. 11, apdo. E (mismo que usa `replay_tax_fifo`).

## Límites conocidos (fase 1)

- Venta de la posición completa: no hay dimensionado parcial (vender solo
  parte de una posición).
- No incluye comisiones de venta hipotéticas (se desconocen).
- No modela la compensación cruzada del 25 % contra rendimientos del
  capital mobiliario: solo se avisa.
- Los saldos pendientes de ejercicios anteriores son estimativos salvo que
  el tenant tenga `tax_prior_losses_pending` (anexo C.3 de la última
  declaración presentada); sin él, la respuesta lo etiqueta como
  estimativo, igual que el informe fiscal.
- La cotización puede estar obsoleta: cada candidato lleva `price_date` y
  `price_stale` (más de 7 días).

## Verificación

- Tests: `data-engine/tests/test_mutation_gaps_tax_harvest.py` (lotes FIFO
  a mano, bloqueo por recompra, FX viejo/ausente, banda de ahorro, puerta
  de temporada, divisa base no EUR, arrastre de pérdidas) y rutas en
  `data-engine/tests/test_taxes_routes.py`.
- Mutación: módulo en `TARGETS` de
  `data-engine/scripts/mutation/run_mutmut.py` (`tax_harvest_service`); sus
  tests entran en el subconjunto del `deploy_gate` por el glob
  `test_mutation_gaps_*.py`.
