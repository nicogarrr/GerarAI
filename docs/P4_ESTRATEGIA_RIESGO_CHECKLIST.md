# Checklist P4: estrategia y riesgo cableados

Estado a 14 de diciembre de 2026. Sin deploy en esta ronda: se fusiona a
`main` y se verifica en el siguiente despliegue con sesión.

Contexto: la auditoría de PRs del 14-12 dejó declarado que los motores
offline fusionados esa noche (Monte Carlo #8698, ejecución sintética
#8705, dimensionamiento por presupuesto de riesgo #8706) quedaban «sin UI
y sin regenerar OpenAPI: cableado posterior», y que sim-vs-real (#8710) y
behavior (#8729) tenían ruta pero sin UI. Este checklist cierra el
cableado de API y deja el resto nombrado, sin fingirlo.

## Hecho en este PR

- [x] `POST /api/strategy-risk/montecarlo`: expone `simulate_equity`
  (deriva zero/historical/rf, aportaciones, objetivo y bust) con semilla
  explícita y avisos del motor en la respuesta.
- [x] `POST /api/strategy-risk/risk-budget`: expone `size_positions`
  (presupuestos, correlaciones opcionales, tope por posición,
  exclusiones declaradas).
- [x] `POST /api/strategy-risk/paper-execution`: expone
  `simulate_stock_execution` con evidencia solo `synthetic` (una
  cotización real no entra disfrazada) y decimales como string en JSON.
- [x] Sesión obligatoria (`get_db`, contexto tenant) en los tres: son
  POST de lectura, no escriben nada ni leen la cartera del tenant.
- [x] Entradas etiquetadas `confianza_entradas`: declaradas por el
  cliente, no verificadas por el servidor (mismo criterio que la cohorte
  demo de sim-vs-real). Nunca se presentan como datos de la cuenta.
- [x] Topes de petición (5.040 retornos, 50 posiciones/matriz) y
  traducción de fuera-de-dominio a 422; el `sin datos` con motivo de los
  motores viaja tal cual, nunca como cero.
- [x] Tests de ruta (`test_strategy_risk_routes.py`): determinismo por
  semilla, serie corta = sin datos, topes, duplicados 422, exclusión sin
  volatilidad, relleno sintético con decimales string, evidencia no
  sintética rechazada y salida JSON finita.

## Pendiente honesto (no hecho aquí)

- [ ] Regenerar OpenAPI (`npm run generate:openapi`): los tres endpoints
  nuevos (y los de sim-vs-real/behavior/comunidad) no están aún en
  `openapi.generated.ts`.
- [ ] UI en el hub Estrategia que consuma Monte Carlo, presupuesto de
  riesgo, ejecución sintética, sim-vs-real y behavior, con estados
  carga/error/ausencia uniformes e i18n es/en.
- [ ] Alimentar Monte Carlo y sizing desde la cartera real del tenant
  (retornos y volatilidades calculados por el servidor) en vez de
  entradas declaradas por el cliente; hasta entonces la etiqueta de
  confianza lo dice.
- [ ] Verificación con sesión tras el despliegue (escritorio y móvil).
- [ ] Ejecutar la suite focal en un entorno autorizado: en esta ronda el
  clon local no pasó el control de riesgo de ejecución y el trabajo fue
  API-only (lectura en texto plano + compilación de sintaxis de los
  ficheros nuevos); los tests viajan en el PR para CI/entorno autorizado.

Investigación, no asesoramiento financiero: cada motor devuelve sus
supuestos y avisos de no-recomendación.
