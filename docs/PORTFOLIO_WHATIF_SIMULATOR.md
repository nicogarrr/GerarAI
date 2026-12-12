# Simulador «¿qué pasaría si…?» (fase 1)

Simulación desechable sobre la cartera real: «si vendo X y aporto Y a Z,
¿cómo quedan concentración, exposición por sector/divisa y dividendo
proyectado?». La respuesta que se quiere ANTES de decidir, sin tocar la
cartera real.

## Qué es y qué no es

- **Es** una recomputación en memoria con posiciones hipotéticas: el
  endpoint `POST /api/portfolio/what-if` lee la cartera, aplica UNA
  modificación y devuelve la cartera actual y la hipotética lado a lado.
- **No es paper trading**: no hay ledger, ni operaciones, ni cartera
  paralela (`paper_trading_service.py`). Nada se guarda.
- **No es estrés histórico** (`historical_stress_service.py`): no hay
  escenarios históricos, solo la foto actual con una posición cambiada.
- **No es el plan de aportaciones** (`plan_contribution_split.py`): no
  reparte ninguna aportación entre posiciones.
- **No es la simulación de venta** (`sale_simulation.py`): esa calcula el
  impuesto de UNA venta; el what-if no incluye impuestos.

## Uso

```json
POST /api/portfolio/what-if
{"ticker": "AAPL", "action": "sell", "quantity": 5, "price": 180.5}
{"ticker": "MSFT", "action": "contribute", "quantity": 10, "price": 420}
```

- `action`: `sell` | `contribute`. Una sola modificación por simulación.
- `ticker`: debe estar ya en cartera (fase 1).
- `quantity`: positiva; en una venta no puede superar la cantidad en cartera.
- `price`: precio por acción en la divisa de la posición, explícito. En una
  venta sin precio se reescala la valoración registrada (el precio por
  acción no cambia). En una aportación sin precio el resultado es
  **SIN_DATOS**: el último cierre NO se usa como si fuera el precio de
  compra y la posición queda sin valor hipotético (excluida de totales y
  pesos, como `missing_fx` en inteligencia).

Respuesta: `current` y `hypothetical`, cada uno con valor total en divisa
base, posiciones (cantidad, valor, peso), concentración (`top_1`, `top_5`,
`herfindahl`, pesos), exposición (sector, país, divisa, factores, mismas
fórmulas que `/portfolio/intelligence`) y dividendo anual proyectado
(bruto, divisa base; réplica de los últimos 12 meses escalada por
cantidad, vía `DividendProjectionService`). `not_persisted` es siempre
`true`. Las respuestas se cachean 120 s por fingerprint del payload y del
estado de la cartera.

## Límites (fase 1)

- Una sola modificación; varias a la vez y comparación lado a lado con más
  detalle quedan para la fase 2.
- Solo posiciones ya en cartera: aportar a un ticker nuevo no está cubierto.
- Sin beta ni correlaciones: recalcularlas exigiría rehacer
  `PortfolioIntelligenceService.build` con pesos hipotéticos (series de
  precios y reconstrucción). Tampoco hay TWR, XIRR ni volatilidad
  hipotética: son métricas de la cartera realizada, no de una foto.
- No es una predicción: concentración y dividendo se recomputan con los
  datos actuales (el dividendo proyectado es INFERIDO, réplica del último
  año, no un dividendo declarado).
- No incluye impuestos ni costes de broker.
- Investigación, no asesoramiento financiero: la simulación no es una
  recomendación de compra o venta.
- Sin datos no es cero: posiciones sin valor en divisa base, sin precio
  explícito en la aportación o sin historial de dividendos se listan en
  `valuation_sin_datos`, `missing_fx` o `dividend.sin_datos` y se excluyen
  de los totales.

## Escenarios de riesgo con atribución (divisa, concentración, tipos)

`POST /api/portfolio/what-if/scenario` amplía el simulador sin duplicarlo:
mismo principio (foto real, en memoria, `not_persisted: true`, comparación
con el caso base sin tocar la cartera), pero el choque es de mercado, no
una operación.

```json
{"kind": "currency", "currency": "USD", "shock_pct": -10}
{"kind": "concentration", "shock_pct": -30}
{"kind": "rates", "shock_pp": 1}
```

- **Divisa**: la divisa extranjera se mueve `shock_pct` % frente a la base
  con el precio nativo constante; solo las posiciones en esa divisa
  aportan impacto, el resto es cero *por supuesto declarado*.
- **Concentración**: solo cae la mayor posición `shock_pct` %; mide cuánto
  del riesgo es una sola posición, sin correlación con el resto.
- **Tipos**: no hay sensibilidad WACC ni duración guardada por posición,
  así que ninguna posición es estimable: todo sale **SIN_DATOS** con motivo
  `sin_sensibilidad_a_tipos_por_posicion` y el impacto total es `null`,
  nunca una cifra con duración inventada.

Respuesta: contribuciones por posición ordenadas por impacto absoluto
(peso, impacto en divisa base y % de la cartera), cobertura estimable
sobre el valor conocido (posiciones y %), lista `sin_datos`, supuestos y
límites. **Cuadre**: cada contribución se redondea a céntimos y el impacto
total es la suma de las contribuciones redondeadas
(`reconciliation.difference_base = 0`). Una posición sin valor en divisa
base es SIN_DATOS: no cuenta como cero y la cobertura lo declara.
Investigación, no asesoramiento financiero: el choque es un supuesto del
usuario, no una predicción.
