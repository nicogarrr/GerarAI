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
| 2 | Resumen diario «qué ha cambiado hoy» | `daily_digest_alerts` + `DailyBrief` existen; falta la tarjeta única desde la última visita y el «sin cambios materiales» honesto |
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

## Lo que falta para que mida de verdad

Instrumentar los emisores: `app_opened` al cargar Inicio,
`portfolio_reconciled` al cuadrar una importación, `thesis_published`
al publicar, `decision_saved` al guardar, `digest_opened` por canal.
Hasta entonces el panel dirá cero, y ese cero es honesto.
