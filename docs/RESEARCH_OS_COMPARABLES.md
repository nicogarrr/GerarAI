# Research OS comparables: huecos y adopción

Revisión documental del 14 de diciembre de 2026. No se ejecutó código de
terceros. Las estrellas y la actividad son una foto de esa fecha; antes de
adoptar una dependencia hay que fijar versión o commit y volver a leer su
`LICENSE` y `NOTICE`.

## Lectura general

GerarAI ya cubre la superficie que diferencia a un research OS: cartera
multicuenta y multidivisa reconciliada, valoración determinista con DCF
inverso, tesis vivas versionadas con citas y PDF, insiders y 13F,
recomendaciones frente a SPY con intervalos de confianza, screener, alertas,
fiscalidad española, comunidad y panel de expertos.

Los comparables maduros ganan en otra capa: contabilidad de cartera auditable,
procedencia y derechos de cada dato, portabilidad de actividades y validación
fuera de muestra de factores y carteras. Ahí están los huecos que conviene
cerrar primero, porque atacan la confianza en la cifra central y no añaden
pantallas duplicadas.

Regla de adopción: patrones, esquemas y fórmulas públicas con implementación
propia. Una dependencia solo entra fijada por versión, tras flag apagado por
defecto y con tests offline. La licencia del código nunca concede derechos
sobre los datos de un proveedor.

## Comparables revisados

### Cartera y patrimonio

| Proyecto | Licencia | Qué aporta frente a GerarAI | Veredicto |
| --- | --- | --- | --- |
| [Ghostfolio](https://github.com/ghostfolio/ghostfolio) | AGPL-3.0 | X-ray: reglas configurables de riesgo (concentración, divisa, región, sector, cuenta); import/export de actividades; tokens API/MCP con scopes; modo presenter que oculta importes | Adoptar patrones |
| [Wealthfolio](https://github.com/wealthfolio/wealthfolio) | AGPL-3.0 | TWR y MWR verdaderos; método de coste elegible; patrimonio neto con pasivos; rebalanceo a pesos objetivo; addons con SDK | Adoptar patrones |
| [Portfolio Performance](https://github.com/portfolio-performance/portfolio) | EPL-1.0 | TTWROR e IRR documentados; importadores de extractos europeos; taxonomías con reparto ponderado para look-through de ETF | Adoptar patrones, no código |
| [LibreFolio](https://github.com/Librefolio/LibreFolio) | AGPL-3.0 | Procedencia de precio por niveles, TWRR frente a MWRR con efecto de timing, asignador PAC/DCA hacia pesos objetivo | Adoptar patrones |
| [Sure](https://github.com/we-promise/sure) | AGPL-3.0 | Patrimonio neto primero, hogar multiusuario, reconciliación de saldos con aviso de deriva | Referencia de UX |
| [rotki](https://github.com/rotki/rotki) | AGPL-3.0 | Taxonomía de eventos normalizada e informe fiscal reproducible con parámetros guardados | Adoptar patrón fiscal |
| [Maybe Finance](https://github.com/maybe-finance/maybe) | AGPL-3.0, archivado en 2025 | Referencia histórica de UX | No adoptar: sin parches |

### Investigación con IA y filings

| Proyecto | Licencia | Qué aporta frente a GerarAI | Veredicto |
| --- | --- | --- | --- |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | Apache-2.0 | Debate analista, alcista, bajista, riesgo y gestor; registro persistente de decisiones y reflexión posterior | Adoptar protocolo, no dependencia |
| [EdgarTools](https://github.com/dgunning/edgartools) | MIT | Filings SEC tipados: 10-K, 8-K, XBRL, Form 4 y 13F con trazabilidad al documento | Adaptador opcional tras flag |
| [Arelle](https://github.com/Arelle/Arelle) | Apache-2.0 | Procesador XBRL/iXBRL con validación ESEF para Europa | Servicio aislado, segundo adaptador |
| [ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) | MIT | Convicción por agente y dimensionado con límites duros en código determinista | Adoptar patrón; no personas de inversores |
| [FinRobot](https://github.com/ai4finance-foundation/finrobot) | Apache-2.0 | Valoración calculada por código con procedencia numérica; el modelo razona y redacta | Referencia metodológica |
| [OpenBB](https://github.com/openbq-org/OpenBB) | Apache-2.0 desde v5 | Modelo de datos estándar agnóstico de proveedor, expuesto a Python, REST y MCP | Adoptar contrato de proveedor |
| [Qlib](https://github.com/microsoft/qlib) | MIT | Pipeline de factores y evaluación con control de fuga temporal | Referencia, no integración completa |
| [FinGPT](https://github.com/AI4Finance-Foundation/FinGPT) | MIT | Sentimiento y extracción de relaciones | No adoptar: pesos antiguos |
| [FinBERT](https://github.com/ProsusAI/finBERT) | Código Apache-2.0, pesos CC BY-NC-SA | Sentimiento financiero local | No adoptar pesos: uso no comercial |

### Cuantitativo y validación

| Proyecto | Licencia | Qué aporta frente a GerarAI | Veredicto |
| --- | --- | --- | --- |
| [skfolio](https://github.com/skfolio/skfolio) | BSD-3-Clause | HRP, HERC, Mean-Risk con CVaR y validación walk-forward con purga | Dependencia opcional tras flag |
| [alphalens-reloaded](https://github.com/stefan-jansen/alphalens-reloaded) | Apache-2.0 | IC, Rank IC, cuantiles, decaimiento y rotación de factores | Patrón o dependencia opcional |
| [pyfolio-reloaded](https://github.com/stefan-jansen/pyfolio-reloaded) | Apache-2.0 | Hojas de resultados normalizadas de rentabilidad y riesgo | Adoptar estructura de informe |
| [bt](https://github.com/pmorissette/bt) | MIT | Estrategias como recetas componibles: calendario, selección, ponderación y rebalanceo | Adoptar patrón de recetas |
| [Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | BSD-3-Clause | Catálogo amplio de medidas de riesgo y Black-Litterman | Alternativa a skfolio, no ambas |
| [QuantConnect LEAN](https://github.com/QuantConnect/Lean) | Apache-2.0 | Motor event-driven con fills, comisiones y margen | Referencia de arquitectura |
| [vectorbt](https://github.com/polakowo/vectorbt) | Apache-2.0 con Commons Clause | Barridos vectorizados rápidos | No adoptar en producto comercial |
| [backtrader](https://github.com/mementum/backtrader) | GPL-3.0, sin mantenimiento | Modelo event-driven conocido | Descartar |

## Huecos priorizados

| # | Hueco | Inspiración | Impacto | Esfuerzo |
| --- | --- | --- | --- | --- |
| 1 | Procedencia de precio por niveles y linaje/licencia por dato, con aviso de calidad donde se decide | LibreFolio, OpenBB | Alto: explica datos antiguos y reduce riesgo de derechos | Bajo-medio |
| 2 | Libro de decisiones de tesis y recomendaciones, evaluado a 30, 90 y 365 días contra benchmark | TradingAgents, ai-hedge-fund | Alto: convierte convicción en métrica medible | Medio |
| 3 | X-ray de cartera: reglas declarativas de concentración, divisa, sector, cuenta, precio obsoleto y efectivo ocioso | Ghostfolio | Alto y visible; alimenta alertas | Bajo-medio |
| 4 | TWRR y MWRR/XIRR lado a lado, con efecto de timing y metodología enlazada en la viñeta (i) | Wealthfolio, LibreFolio, Portfolio Performance | Alto: credibilidad de Inicio=Cartera | Medio |
| 5 | Validación de `pro_score` y factores: IC, cuantiles, decaimiento, rotación, señal en t y entrada en t+1 | alphalens-reloaded, Qlib | Alto: saber si la puntuación predice algo | Bajo-medio |
| 6 | Import/export portable de actividades con esquema versionado, vista previa y deduplicación | Ghostfolio, Wealthfolio | Alto: activación y confianza | Medio |
| 7 | Rebalanceo y asignador DCA hacia pesos objetivo con restricciones del bróker | LibreFolio, Wealthfolio | Alto: conecta DCA con una decisión concreta | Medio |
| 8 | Extracción tipada de filings US y EU con contrato de procedencia común | EdgarTools, Arelle | Alto para citas exactas e insiders | Medio |
| 9 | Comparador walk-forward de carteras con purga, costes y rotación | skfolio | Alto en Laboratorio | Medio |
| 10 | Protocolo de debate con disenso persistido e invalidación registrada | TradingAgents, FinRobot | Medio-alto cuando vuelva la cuota de IA | Medio |
| 11 | Tokens API/MCP con scopes de solo lectura y sin valores monetarios | Ghostfolio, OpenBB | Medio-alto para comunidad | Bajo-medio |
| 12 | Modo presenter que oculta importes y objetivos FIRE desde la cartera real | Ghostfolio, Wealthfolio | Medio: capturas y retención | Bajo |

## Primeras tres entregas

### 1. Procedencia y linaje de datos

Flag sugerido: `DATA_LINEAGE_V2`, apagado por defecto.

- Cada observación lleva proveedor, conjunto de datos, clase de licencia,
  fecha de observación, fecha de publicación, fecha de descarga, frescura,
  atribución, uso comercial permitido y redistribución permitida.
- El precio declara su nivel de procedencia: mercado, media de operaciones,
  arrastrado o ausente, con fecha y fuente junto a la cifra.
- Un aviso de calidad lista las posiciones afectadas y qué acción lo resuelve.
- La exportación bloquea campos marcados como uso personal o extracción sin
  derechos.
- Tests de contrato para una fuente de precios, SEC y una fuente macro oficial.

### 2. Libro de decisiones y evaluación posterior

Sin dependencia externa y sin modelo de lenguaje.

- Registro por decisión: empresa, fecha, tipo (tesis, recomendación o
  experto), convicción, precio y benchmark en el momento, horizonte, tesis,
  disenso, invalidación y enlaces a citas.
- Trabajo determinista que rellena el retorno a 30, 90 y 365 días.
- Vista «qué dijimos y qué pasó» con sesgos declarados: supervivencia,
  fuga temporal y selección de ejemplos.
- Tests con precios de ejemplo y fechas fijas.

### 3. X-ray de cartera

Flag sugerido: `PORTFOLIO_XRAY`, apagado por defecto.

- Reglas declarativas propias: concentración por posición, sector, divisa y
  cuenta; precio obsoleto; efectivo ocioso.
- Cada hallazgo lleva severidad, umbral, valor medido y explicación en una
  línea, con el detalle tras la viñeta (i).
- La misma regla alimenta la tarjeta de Cartera y las alertas, sin duplicar
  lógica.

## Límites que no se cruzan

- No usar pesos ni datos con licencia no comercial, ni código con Commons
  Clause, en un producto que pueda cobrarse o alojarse para terceros.
- No ampliar fuentes de precios o fundamentales sin derechos verificados de
  visualización y redistribución; la licencia del cliente no cubre el dato.
- No presentar un backtest como fiable sin universo point-in-time, costes y
  entrada en la siguiente sesión.
- No copiar personas, marcas ni implementación de los comparables: patrones
  con código propio y atribución cuando la licencia lo exija.
- La convicción y el precio objetivo se mantienen como investigación con
  fuentes, confianza, riesgos, horizonte e invalidación, sin ejecución de
  órdenes.
