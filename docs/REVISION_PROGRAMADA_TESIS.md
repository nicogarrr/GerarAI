# Revisión programada de tesis

Decisión de producto (fase 1). La tesis es el núcleo del producto —preservar
memoria, contrastar evidencia, monitorizar cambios— pero hasta ahora solo se
revisaba cuando algo externo la tocaba: una noticia material, un claim
clasificado o una regla de invalidación. Nada decía «esta tesis lleva 9 meses
sin revisarse y han pasado dos resultados desde entonces». Para un usuario con
cientos de tesis publicadas, el riesgo silencioso es la tesis que se pudre
sin que ningún evento la marque.

## Qué es (y qué no es)

- **Es** un cálculo determinista sobre fechas que ya existen: fecha de la
  última versión publicada de la tesis y fechas de resultados del ticker.
- **No es** una invalidación. Una tesis caducada no está refutada: ningún dato
  ha saltado sus criterios. Por eso la severidad nunca es `critical` y el
  texto de la tarjeta lo dice explícitamente: «No es una invalidación: solo
  ha vencido el plazo de revisión programada».
- **No es** un nuevo sistema de alertas: es una fuente más de «Requieren
  atención» en /inicio, junto a los cambios de tesis pendientes. No crea
  revisiones, no crea alertas y no notifica nada en fase 1.

## Cadencia (decisión de producto)

| Empresa | Cadencia |
| --- | --- |
| General | **12 meses** |
| Fase temprana (`company_type = pre_revenue`) | **6 meses** |

Razonamiento: una tesis de una empresa sin ingresos se mueve con cada hito
(primeros ingresos, financiación, lanzamiento) y caduca antes; una tesis de
una empresa madura con fundamentales estables aguanta un año. El `company_type`
es texto libre en el modelo, así que la lista de tipos «rápidos» es
deliberadamente corta (hoy solo `pre_revenue`): ampliarla exige revisar qué
valores reales toma en producción, no adivinarlos.

Configuración por entorno (sin cambios de código):

- `THESIS_REVIEW_CADENCE_MONTHS` (defecto 12)
- `THESIS_REVIEW_FAST_CADENCE_MONTHS` (defecto 6)
- `THESIS_REVIEW_FAST_COMPANY_TYPES` (defecto `pre_revenue`, lista separada por comas)

No hay cadencia por empresa en fase 1: requeriría un campo nuevo y una
migración. Si el ruido lo exige, es el siguiente paso antes que tocar los
umbrales globales.

## Regla

- **Ancla**: `created_at` de la última `ThesisVersion` con estado `final` o
  `published` de la empresa. Publicar una versión nueva reinicia el reloj.
  Un borrador nunca lo reinicia (mismo conjunto de estados que
  `thesis_invalidation_rules.RULES_ALERT_STATUSES`).
- **Debida**: `ahora >= ancla + cadencia` (meses de calendario, no 30 días).
- **Resultados sin revisar**: filas de `EarningsDate` del ticker con fecha
  posterior al ancla y no futura. Una fecha futura es un resultado pendiente,
  no uno sin revisar.
- **Severidad**:
  - `high` si hay al menos 1 resultado publicado desde la última revisión sin
    revisar, o si la tesis lleva sin revisarse el doble de la cadencia.
  - `medium` si solo ha vencido el plazo.
  - Nunca `critical` ni `low`. La escala (8 = high, 5 = medium) es la de
    `ReviewAlertService._severity`, para que /inicio y la bandeja etiqueten
    igual.
- **Ámbito**: solo empresas seguidas o en cartera, como los cambios
  pendientes. Con cientos de tesis publicadas, un umbral sin ámbito
  inundaría /inicio.
- **Sin duplicados**: una empresa con cualquier revisión abierta
  (`open` / `in_progress`) no genera elemento de caducidad; su revisión ya
  está en la bandeja. Y en la mezcla de /inicio, si la empresa ya tiene un
  cambio pendiente, ese gana (un elemento por empresa).
- **Orden**: severidad descendente; dentro de ella, la más vencida primero.

## Dónde aparece

- Backend: `app/services/thesis_review_due_service.py`
  (`due_thesis_reviews`, `review_due_status`, `merge_attention_items`).
  La ruta `GET /api/watchlist/attention-thesis` mezcla cambios pendientes y
  revisiones debidas con `merge_attention_items` (límite 100, truncado a 99
  como antes). El elemento debido lleva `kind="review_due"`,
  `thesisVersionId`, `earningsSinceReview` y `lastReviewedAt`; su `id` es el
  de la versión de tesis porque no hay `ThesisChange`.
- Frontend: `components/HomeAttention.tsx` distingue `kind="review_due"`:
  título «Revisión programada pendiente», destino a la ficha de la tesis
  (`/research/{symbol}?view=thesis`), sin contador de cambios.

## Ruido: qué hacer si /inicio se llena

1. Comprobar cuántas son debidas por antigüedad sin resultados (severidad
   media): si dominan, la cadencia general es corta; subir
   `THESIS_REVIEW_CADENCE_MONTHS` antes que silenciar.
2. Si una empresa concreta genera ruido, la palanca es la cadencia por
   empresa (pendiente, ver arriba), no un filtro ad hoc en el frontend.
3. No bajar la severidad de las debidas con resultados: ese es justo el caso
   que la funcionalidad existe para cazar.

## Fase 2 (fuera de esta PR)

Recordatorio por Telegram/email con cooldown y enlace directo a la ficha
(`NotificationService`). No se hizo en fase 1 a propósito: primero medir
cuántas tesis caducan en /inicio con el umbral elegido y ajustar la cadencia
con datos reales, antes de empujar notificaciones.
