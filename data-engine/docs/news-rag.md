# RAG de noticias (W-G2)

Estado: **implementado y cableado, apagado por defecto.** Flag:
`NEWS_RAG_ENABLED=false`. Con el flag apagado ni la ingesta ni la busqueda
RAG tocan Qdrant; la valoracion sigue recibiendo su pack de evidencia
desde la BD. Sin corpus ingerido hasta que se encienda el flag y corra el
actor `refresh_ticker_news`.

## Que resuelve

Las noticias no entraban en Qdrant ni en la valoracion
(`valuation_service.py` tenia 0 referencias a rag/knowledge/news; solo se
citaban las ultimas 4 en chat, research assistant, alertas/tesis). Ahora:

1. Las noticias de feed se ingieren en su propia coleccion Qdrant
   (`news_rag_v1`) con TTL/decay por fecha y `date_source` verificado.
2. `ValuationService` adjunta un pack de evidencia de noticias
   (`result["news_evidence"]`) en cada valoracion, sin tocar ningun numero.

## Piezas

- `app/services/news_rag.py` — ingesta, busqueda y poda. Reutiliza
  `KnowledgeStore` y `LocalEmbedder` del RAG de conocimiento (misma
  geometria denso+sparse, modelo `knowledge_rag_dense_model`, 1024 dims).
  NO modifica ese modulo: la unificacion de los RAG es de W-G3 y la
  migracion de embeddings de W-G4.
- `app/services/news_valuation.py` — pack de evidencia + gancho para
  `ValuationService`. Puro y sin Qdrant: el buscador RAG llega como
  callable opcional.
- `app/workers/dramatiq_app.py::refresh_ticker_news` — tras el barrido RSS
  (Yahoo + Google News, 15 min) ingiere best-effort las noticias del
  barrido; un fallo no tumba el actor y queda en `news_rag` del resultado.

## Reglas fail-closed

- **Fecha verificada o no se indexa.** Solo `metadata.date_source` en
  `{"source", "gdelt_first_seen"}` (misma semantica que `ensure_news` en
  `news_service.py`: fecha de publicacion del feed, o primera deteccion
  GDELT). Con `ingested_at_fallback` o `unknown` la fecha es la de ingesta
  y nunca se promociona: esa noticia no entra en Qdrant (el decay y el TTL
  serian mentira). En el pack de valoracion desde BD si aparece, con su
  `date_source` y sin peso de frescura (`decay_weight: null`).
- **Solo fuentes de feed.** Excluidas `seed` / `manual` / `test` / `dummy` /
  `placeholder` (mismo conjunto que el indice de salud de `news_events`).
  La dedup por URL + titulo + gate Jev >= 0,85 ya la hace la ingesta de
  feeds; el upsert es idempotente por `news_id` (uuid5 estable).
- **TTL/decay.** Un punto mas viejo que `NEWS_RAG_MAX_AGE_DAYS` (90 por
  defecto) no se devuelve en busqueda; `prune_expired_news` lo borra de la
  coleccion. Peso de frescura `0.5 ** (edad_dias / half_life)` (half-life
  30 dias por defecto) multiplicando la puntuacion RRF (k=60, igual que el
  RAG de conocimiento), nunca sustituyendola.
- **La valoracion no inventa senal.** El pack solo anade evidencia
  (titulo, fuente, URL, fecha, `date_source`, materialidad, direccion de
  impacto, `requires_update` / `affected_thesis`) y recuentos
  deterministicos. Si alguna noticia pide revision de tesis, marca
  `trace.news_review_required = true`. No ajusta valor, margen de seguridad
  ni escenarios. Sin noticias: `status: "no_news"`. Con RAG y BD caidos:
  `status: "unavailable"`. En ambos casos la valoracion sigue intacta.
- **Aviso.** El pack lleva `disclaimer`: «No es asesoramiento financiero
  (Not financial advice): las noticias son evidencia para la valoración,
  no una recomendación.»

## Flags (Settings, `app/core/config.py`)

| Flag | Defecto | Efecto |
| --- | --- | --- |
| `NEWS_RAG_ENABLED` | `false` | Enciende ingesta + busqueda RAG de noticias |
| `NEWS_RAG_COLLECTION` | `news_rag_v1` | Coleccion Qdrant (propia) |
| `NEWS_RAG_MAX_AGE_DAYS` | `90` | TTL: edad maxima indexada y devuelta |
| `NEWS_RAG_HALF_LIFE_DAYS` | `30.0` | Half-life del peso de frescura |
| `NEWS_RAG_TOP_K` | `5` | Noticias del pack de valoracion |

La geometria (modelo/dims) es la del RAG de conocimiento
(`KNOWLEDGE_RAG_DENSE_MODEL` / `KNOWLEDGE_RAG_DENSE_DIMS`): cambiar el
modelo exige coleccion nueva, igual que en `knowledge_rag_v2`.

## Contrato del pack (`result["news_evidence"]`)

```json
{
  "status": "ok | no_news | unavailable",
  "source": "news_rag | db | none | unavailable",
  "rag_status": "ok | unavailable | not_configured",
  "as_of": "2026-12-07",
  "company_ticker": "ASTS",
  "disclaimer": "No es asesoramiento financiero (Not financial advice): ...",
  "items": [
    {
      "news_id": 123, "title": "...", "text": "...",
      "source": "yahoo", "url": "https://...",
      "published_date": "2026-12-05", "date_source": "source",
      "decay_weight": 0.93, "score": 0.031,
      "materiality_score": 8, "impact_direction": "negative",
      "event_type": "general", "requires_update": true,
      "affected_thesis": false
    }
  ],
  "counts": {"total": 5, "material": 1, "negative": 1, "review_required": 1},
  "review_required": true
}
```

`material` = `materiality_score >= 7` (mismo umbral que abre revision de
tesis en `news_service.py`). `score` es la puntuacion RRF con decay (solo
con `source: news_rag`); desde BD es `null`.

## Limites conocidos

- Una noticia por punto (titular + resumen, max. 4000 caracteres): no hay
  chunking padre/hijo; es contenido corto y la noticia entera es la cita.
- La busqueda RAG filtra por `company_id` + `tenant_id` + ventana TTL;
  no hay reranker (el de conocimiento es opt-in y no se reusa aqui).
- El gancho de ingesta vive solo en `refresh_ticker_news` (RSS 15 min).
  Las noticias GDELT/SEC/IR entran igual en el RAG porque la ingesta lee
  de la BD, no del lote recien barrido — pero solo cuando corre el actor
  RSS. Si el barrido RSS se para, el RAG se queda desactualizado aunque
  sigan entrando noticias por otras vias (ver `prune_expired_news` para
  limpiar lo caducado).
- Sin backfill historico: solo se indexa la ventana de TTL hacia atras
  desde el primer barrido con el flag encendido.
