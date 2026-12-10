# GerarAI: cierre del despliegue y datos en navegador

Responsable: piloto del despliegue. Un 200 de portada o salud no sustituye autenticación ni identifica las imágenes. Completar los pasos por orden y registrar `pasa`, `falla` o `no verificado` junto con corte UTC y evidencia. No correr durante backup, no restaurar sobre producción, no regenerar, no activar alertas y no llamar al proveedor LLM desde el smoke.

## 1. Antes de abrir la sesión de QA

- Anotar SHA esperado, revisión efectiva de imagen/worker y revisión devuelta por salud. Usar la matriz de imágenes cuando esté desplegada; si un servicio no tiene etiqueta verificable, anotar `desconocido`, no copiar el SHA de otro contenedor.
- Anotar revisión Alembic esperada por artefacto y revisión efectiva de la BD vía lectura autorizada. No ejecutar una migración para que la prueba pase. Comprobar `/`, `/api/health` y la salud interna del backend; distinguir salud básica de preparación de dependencia.
- Anotar `df` y espacio del plan de rollback. Confirmar backup reciente, verificación de integridad y ensayo de restauración en destino aislado. No anunciar restaurabilidad si solo existe un archivo. Registrar fecha, resultado y revisión del ensayo.
- Registrar modos de servicio: vector v2, legado y léxico observados, datos ingiriéndose, narrativa de tesis disponible/degradada, y funciones no desplegadas. **No volcar entorno**, tokens, cookies, URL de conexión ni archivos de configuración.

## 2. Siete lecturas con QA autorizado

Abrir la ruta válida de acceso y usar cuenta QA acordada. Registrar evidencia saneada (pantalla, la petición afectada y un dato no privado), no la sesión ni los encabezados. Si se redirige al acceso o falla la autorización, el bloque completo queda `no verificado`, aunque el HTML devuelva 200. Usar un solo ticker de comparación que exista tanto en cartera como en watchlist de QA, identificado por ticker + bolsa + divisa; registrar un segundo caso con datos ausentes y no sembrar producción. Estados de carga no cuentan como datos.

| Flujo | Leer | Contraste | No hacer |
|---|---|---|---|
| Inicio | bloques de cartera, watchlist, alerta y tesis | revisar que coincidan con sus detalles con la misma ventana y fecha | no refrescar conexiones |
| Cartera | posición y ledger existentes, cierre vs FX de base | fuente, fecha, divisa de mercado/base y cantidad; no confundir cero con ausente | no importar ni operar |
| Watchlist | fila existente del mismo ticker | bolsa, cierre, fecha, divisa, última tesis | no añadir ni quitar |
| Ficha | el mismo ticker, precio y panel de datos | separar precio de último cierre, spot y usado por valoración, registrar proveedor/sesión | no refrescar snapshot |
| Biblioteca | documento permitido y página/chunk | abrir fuente y comprobar identidad, fecha/página y permiso; separar búsqueda/traza de prueba LLM (pausada) | no subir/indexar ni chat de modelo |
| Tesis | una versión ya publicada, con historial | fecha de inputs, modo si existe, fuentes y precio de la versión; null histórico no significa factual | no generar/aprobar |
| Alertas | reglas y disparos existentes | reconciliar ticker y canal; diferencia regla configurada de entrega ya confirmada | no disparar, enviar ni crear |

Para hallazgos, anotar `flujo | endpoint | emisor | valor y unidad | fecha fuente/as-of | fecha ingesta | caché/edad si visible | estado y referencia`. Si no consta fecha o proveedor, anotarlo y dejar el criterio en fallo o no verificado; no inventar un SLA. Una pantalla con simulación explícita no representa datos de mercado. Detener si aparece un flujo de escritura o consumo no esperado.

## 3. Muestra viva de tesis y noticia: lectura, no generación

Con permiso de lectura, congelar antes de puntuar seis versiones existentes (si hay muestra suficiente): tres de cartera, tres de watchlist, al menos tres sectores, conservando ejemplos de análisis, compendio y dato insuficiente cuando realmente existan. Registrar solo IDs autorizados, ticker/bolsa, fecha, status y modo. No completar huecos con otra versión sin registrar la causa ni filtrar solo éxitos.

Por versión puntuar sí/no/no verificable: afirmación principal ligada a documento/fecha/emisor; valoración ligada a los inputs y divisa de esa versión; objeción o escenario rival con evidencia; catalizador ligado a hecho confirmado o marcado explícitamente como hipótesis; noticias con fecha de publicación identificada (no usar fecha de ingesta como sustituto). Comprobar en la fuente una muestra de noticias de emisores sin mezclar sectores/bolsa y marcar cuándo duplicados recientes desplazan una publicación material. El total de filas por ingesta no mide actualidad de publicaciones. Reportar denominador y cada discrepancia, no solo aprobación global. Las versiones históricas sin modo quedan `desconocido` salvo que haya evidencia directa del modo.

Solo al terminar estas lecturas se decide si el canario de narrativa tiene un candidato. Nunca inferir cuota de un texto existente; canario y prueba de consultas por las tres rutas del RAG siguen sujetos a su puerta de coste y al entorno aislado.
