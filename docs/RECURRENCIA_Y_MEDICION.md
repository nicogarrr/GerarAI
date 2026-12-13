# Recurrencia y medición de producto

Orden de Nicolás 2026-12-12: qué haría que un usuario vuelva cada día y
cómo saberlo sin trackers de terceros.

## El recorrido diario de 2 minutos (diseño)

La visita diaria no es «mirar precios» (eso lo gana Investing.com): es
cerrar lo que cambió en **tu** tesis y **tu** cartera.

1. **0:00 — Qué ha cambiado hoy** (Inicio): una sola tarjeta con lo
   material desde la última visita: aviso de tesis con cita exacta,
   resultado de cartera de la última sesión, catalizadores de los
   próximos 7 días. Si no hay nada material, lo dice («sin cambios
   materiales») en vez de rellenar con ruido.
2. **0:40 — Decisión pendiente**: como mucho una, la más material, con
   importe/peso en cartera y botones mantener/ampliar/reducir/salir/
   vigilar. Guardarla es el final del recorrido, no otro resumen.
3. **1:30 — Seguimiento**: posiciones y watchlist con sobre/infravalorado
   frente al valor justo canónico (rango, no cifra falsa) y próximo
   catalizador por posición.
4. **2:00 — Cierre**: «al día» con la fecha de la próxima revisión
   programada. Nada de rachas, insignias ni notificaciones spam: el
   motivo de volver mañana es que mañana puede cambiar una tesis.

## Palancas, en orden

| # | Palanca | Estado en código |
|---|---|---|
| 1 | Aviso de tesis con cita → decisión guardada | Piezas existen (ResearchReview, DecisionJournalEntry, revisión programada); falta cerrar el recorrido en Inicio con una sola decisión pendiente |
| 2 | Resumen diario «qué ha cambiado hoy» | `daily_digest_alerts` produce `digest_items` reales y ya los consumen correo, Telegram, la tarjeta de alertas/Inicio (mayores movimientos, sin datos y hueco de sesión nombrados, cero exacto como «sin variación») y el digest de Cartera → Movimientos; `DailyBrief` sigue sin productor/consumidor y falta la tarjeta única desde la última visita |
| 3 | Resultados de su cartera | Digest con cierres y «sin datos» honesto ya existe |
| 4 | Seguimiento sobre/infravalorado | Valor justo canónico en Inicio/ficha; falta ordenar el seguimiento por distancia al rango |
| 5 | Catalizadores próximos | Calendario de resultados + `Catalyst`; falta fundirlo en la tarjeta diaria |
| 6 | Decisión pendiente de revisar | `thesis_review_due_service` (caducidad) existe sin notificar; falta fecha de próxima revisión visible al cerrar |

## Medición (esta PR)

Eventos propios en `product_events`, allowlist cerrada sin texto libre,
actor seudonimizado (sha256 truncado), sin cookies ni terceros.
Definiciones exactas en `data-engine/app/services/product_metrics.py`:

- **Activo un día**: ≥1 evento de la allowlist (día Europe/Madrid).
- **DAU/WAU/MAU**: actores distintos hoy / 7 / 30 días; stickiness DAU/MAU.
- **Activación**: primera cartera reconciliada **y** primera tesis publicada.
- **Retención D1/D7/D30**: cohorte por `account_created` (o primer
  evento), activo exactamente el día D+n; cohortes inmaduras fuera.
- **Recurrencia**: ≥2 días activos en 7, ≥4 en 30.

Panel interno: `GET /api/product-metrics/summary`, solo propietario
(`GLOBAL_ALERT_OWNER_USER_ID`, fail-closed sin configurar).
Ingesta: `POST /api/product-metrics/events` firmado.

## RGPD

- Base: interés legítimo en medir uso agregado del propio servicio;
  minimización por diseño (enumerados, sin tickers/importes/texto).
- Sin consentimiento de cookies porque no hay cookies ni terceros;
  si algún día se añade algo no esencial, consentimiento previo.
- Retención `PRODUCT_EVENT_RETENTION_DAYS` (400) con purga en
  `retention_service`; borrado de cuenta elimina las filas
  (`privacy_service`).
- Pendiente antes de cobrar: reflejar esta medición en la política de
  privacidad pública (hoy pendiente de validación jurídica).

## Activación <5 min y primera decisión (frente 1.000 MAU)

- **Tiempo a activación en minutos** desde el primer evento (o
  `account_created`): mediana, p90 y % activado en ≤5 minutos. Es la
  cifra que decide si el onboarding funciona; sin emisores de
  `portfolio_reconciled` + `thesis_published` dice cero, honesto.
- **Embudo onboarding** por paso (`cartera/seguir/brief/tesis/alertas`),
  actores distintos primera vez, sin duplicar reintentos.
- **Primera decisión**: actores con `decision_saved`, % de activados
  que llegan a ella y minutos medianos hasta guardarla.
- **Retención por activación**: D7/D30 de activados vs no activados,
  para comprobar que activar retiene y no solo engorda el embudo.
- Emisores servidor best-effort (`emit_product_event`, tras el commit
  de la acción, nunca la rompe): `decision_saved` al crear la entrada
  del diario, `alert_created` al crear la regla, `watchlist_item_added`
  solo en alta nueva. `app_opened` ya se emitía desde Inicio.
- **Activación ya medible**: `portfolio_reconciled` al confirmar una
  importación (commit genérico con filas insertadas, CSV IBKR) o una
  sincronización IBKR (`status=imported`); reimportar sin cambios y los
  `dry_run` no emiten. `thesis_published` en la transición real a
  `published` dentro de `apply_approval_decision` (único punto de
  publicación), solo con usuario en sesión: el barrido del universo y
  el poller de Telegram no cuentan como activación de nadie.

## Lo que falta para que mida de verdad

`account_created` al aprobar la cuenta (la aprueba un admin: emitirlo
con el actor correcto exige un canal interno, no la sesión del admin) y
`digest_opened` por canal al abrir el deep link (los enlaces aún no
llevan canal). Hasta entonces esas cifras dirán cero, y ese cero es
honesto. El tiempo a activación se mide desde el primer evento mientras
no exista `account_created`.

El embudo de onboarding ya no depende de la tarjeta de primeros pasos:
cada paso se deriva en el servidor, en el único punto de ingesta
(`record_event`), de la acción real que lo completa — cartera
reconciliada, primer valor seguido, brief visto, tesis publicada,
primera alerta — una sola vez por actor y paso. Si el usuario completa
el paso fuera de la tarjeta, cuenta igual; si no lo completa, cero.
