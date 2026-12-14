# Investigación incremental, caché por ticker y cola de precálculo

P0 de rendimiento/coste de la investigación por empresa
(`app/services/research_cache.py`).

## Problema

`ThesisService.generate` ya era idempotente por huella de evidencia,
pero el atajo llegaba después de recoger evidencia (red), correr el
pipeline de expertos (LLM), construir el modelo fundamental y valorar.
Repetir la investigación de un ticker sin cambios costaba lo mismo que
hacerla de cero.

## Piezas

1. **Huella material barata** (`material_fingerprint`): hash solo-BD de
   documentos, hechos financieros, noticias guardadas y último precio,
   más versiones de motor/prompt/convención de margen e idioma. Sin red
   y sin LLM.
2. **Caché por ticker**: la huella se estampa en
   `ThesisVersion.valuation_basis["material_fingerprint"]` al persistir
   (sin migración) y se espeja en Redis como
   `research_ticker:tenant:{id}:{TICKER}` con TTL. Si la huella actual
   coincide con la de la última versión y ésta sigue fresca
   (`RESEARCH_CACHE_MAX_AGE_HOURS`, 20 h por defecto),
   `generate` devuelve la versión existente sin red ni LLM. Pasada la
   ventana se vuelve a recoger evidencia externa aunque la BD no haya
   cambiado: un filing aún no ingerido no queda tapado por la caché.
   La BD manda; Redis es espejo y todo es fail-open. Nunca aplica con
   `force_new_version` ni con narrativa profunda pedida.
3. **Cola de precálculo** (actor `precompute_research`, clase
   `calculo`, cron 06:40 UTC): recorre cartera primero y watchlist
   después (respetando `WatchItem.auto_analysis_enabled`), salta los
   tickers con caché vigente y encola el resto por la vía existente
   (`review_theses` por ticker, coalescido 20 h), con tope
   `RESEARCH_PRECOMPUTE_LIMIT` por tenant y corrida.

## Interruptores

| Variable | Defecto | Efecto |
| --- | --- | --- |
| `RESEARCH_INCREMENTAL_ENABLED` | `true` | Atajo incremental en `generate` (solo ahorra). |
| `RESEARCH_CACHE_MAX_AGE_HOURS` | `20` | Ventana de frescura de la caché; `0` = nunca reutilizar. |
| `RESEARCH_PRECOMPUTE_ENABLED` | `false` | Cola de precálculo. Apagada: encenderla adelanta la misma generación que haría la revisión diaria, así que gasta cuota antes de que se abra la ficha. Activar tras medir. |
| `RESEARCH_PRECOMPUTE_LIMIT` | `25` | Máximo de tickers encolados por tenant y corrida. |

## Límites honestos

- Las versiones anteriores a esta pieza no llevan huella estampada: la
  primera generación completa que las reutiliza por la huella completa
  las estampa y entran en caché.
- La huella incluye el último precio: un precio nuevo es cambio
  material (mismo criterio que la huella completa existente), así que
  en días de mercado la caché ahorra repeticiones del mismo día, no la
  regeneración diaria.
- El precálculo no genera nada por sí mismo: encola `review_theses`,
  que conserva su coalescencia, presupuesto y manejo de errores.
