# Tesis: plan de comprobación de narrativa

**Pausado.** No regenerar por una estimación de la fecha de renovación. El piloto debe verificar cuota real de OpenCode Go y la ruta/modelo sin cargo autorizado, despliegue y SHA efectivos, y que el generador no pueda saltar a una ruta de pago. Un canario es una sola generación, no un lote ni una publicación automática. Si no se puede asegurar el límite antes de generar, seguir en pausa.

## Preparar sin generar

1. Con cuenta de QA/tenant autorizado, seleccionar un emisor permitido de la cartera/seguimiento de QA con datos primarios, valoración y cierre vigentes, y una versión previa con buena cobertura pero narrativa factual tras el problema de cuota. Excluir `blocked`, `insufficient_data`, bajas, y candidatos con correcciones de datos o publicación pendientes. Si no se verifican candidatos, dejar los tickers en blanco.
2. Registrar ticker/bolsa, ID y estado de la versión anterior, fecha y estado de las fuentes, modos si existen, y SHA de backend/worker. No copiar textos privados al informe. Comprobar `GET /api/thesis/jobs?ticker=...`; si ya hay trabajo en curso o posterior a la ventana afectada, no duplicarlo.
3. Preparar dos lecturas para el mismo emisor: la última versión y su historial. Mantener el mismo ticker y revisión después del canario. Congelar también un segundo emisor como reserva, sin generar ni encolar para él.

## Solo tras confirmar cuota y autorización

El operador autorizado inicia un solo trabajo por el flujo existente (`POST /api/thesis/generate-async`); conserva el ID y la petición idempotente, y verifica fase/resultado por `GET /api/thesis/jobs/{id}`. Un 202 no significa ejecución exitosa ni publicación. `GET /api/thesis/{ticker}/latest` e historial verifican la versión persistida. No llames a la ruta de aprobación durante la prueba.

El canario pasa si el trabajo termina, se persiste una versión con modos efectivos por sección coherentes con el contenido y los agregados del worker, los números siguen atados a su fuente/fecha y no cambian por la prosa, y las afirmaciones enlazan su evidencia. La narrativa `factual` o `static` es un fallback honesto, no recuperación editorial. Si no hay una sección `llm` donde se esperaba, vuelve el 429, cambia un dato sin causa comprobada o falla una cita, detener sin reencolar ni publicar. Proponer siguiente lote solo a partir del resultado medido del canario. Prohibido editar la tesis a mano para producir un resultado aprobable.
