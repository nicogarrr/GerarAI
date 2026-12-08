# Niveles de entrada por valoración (margen de seguridad)

Fecha: 2026-12-07. Fase 1: proveedor + tests + lectura en la pasada diaria,
sin UI nueva salvo el texto del aviso. El badge en watchlist/ficha queda para
la fase 2.

## El problema

Había dos formas de saber «¿compro?» y ambas miraban solo el precio contra su
propia historia: el motor DCA (niveles 1X–4X) y su proveedor
(`dca_level_provider.py`). Faltaba la otra mitad: ¿está barato contra su
valor? El valor justo canónico ya existía (`fair_value_service.py`), pero
ningún aviso saltaba cuando el precio entraba en zona de compra por
valoración.

## La regla (decisión de producto)

El margen de seguridad es `(V − P) / V` en tanto por uno — la misma convención
que `ThesisVersion.margin_of_safety` y `margen_seguridad_pct` de
`thesis_invalidation_rules.py` — donde `V` es el valor justo canónico y `P`
el último cierre asentado. Se traduce a nivel 1–4 con los umbrales de
`ValuationLevelParams` (por defecto):

| Margen | Nivel | Lectura |
| --- | --- | --- |
| ≥ 50 % | 4 | Descuento excepcional |
| ≥ 35 % | 3 | Descuento profundo |
| ≥ 20 % | 2 | Margen de seguridad clásico |
| < 20 % | 1 | Sin descuento suficiente (normal) |

Por qué estos umbrales: el 20 % es el mínimo clásico que pedía Graham antes
de comprar; el 35 % y el 50 % reservan los niveles 3 y 4 para descuentos
profundos y excepcionales, que deben ser raros. El empate en un umbral sube
al nivel superior (`>=`); es la única interpretación que no deja un margen
exactamente en el corte sin nivel.

**Los umbrales son ajustables tras uso real**: se cambian en
`ValuationLevelParams` (con su `version`, que viaja en cada lectura para
trazabilidad), no en el código del proveedor. Si tras meses de uso los
niveles 3–4 no saltan nunca o saltan demasiado, se revisan aquí y se
documenta el cambio.

## Qué valor justo manda

El proveedor no elige: reutiliza `fair_value_service.resolve_fair_values`,
que ya resuelve los desplazamientos entre tesis y motor (`choose`):

1. tesis publicada vigente (< 180 días, inputs y motor vigentes);
2. motor publicable;
3. tesis desplazada (inputs más nuevos / motor de otra versión), servida marcada;
4. tesis antigua;
5. motor orientativo.

Cuando tesis y motor discrepan, manda la precedencia de siempre; el proveedor
solo lee el resultado. La fuente ganadora (`tesis` / `motor` / ...) viaja en
la lectura y en el texto del aviso.

## Cuándo NO hay lectura (nunca se inventa un nivel)

- Sin valor justo publicable (`SIN_DATOS`): no hay lectura, ni estado, ni aviso.
- Valor justo desactualizado (`stale=True`: tesis antigua o desplazada según
  `choose`): no hay lectura. Jamás un nivel con datos viejos.
- Sin precio (o precio no positivo): no hay lectura.

La lectura `provisional` existe solo para el precio: si el último cierre
asentado no es el de hoy, el nivel puede cambiar con el próximo cierre. Con
cierre de hoy es `confirmed`.

## Avisos: el esqueleto, entero

El proveedor implementa la costura `LevelProvider` de
`entry_level_alerts.py` y la evaluación (`valuation_level_service.py`) reusa
el esqueleto sin tocarlo: aviso solo al **subir** a un nivel ≥ 2 desde el
último nivel guardado, deduplicación por **mes de señal**, idempotencia,
estados `provisional`/`confirmed`, y texto informativo que nunca es una orden.

Dos diferencias con el DCA, deliberadas y documentadas:

- **Primera lectura**: el esqueleto avisa en la primera lectura ≥ 2 (no había
  estado previo). El DCA, en cambio, siembra en silencio la primera vez. La
  primera pasada de valoración con los avisos encendidos puede avisar de
  varios tickers a la vez; es el comportamiento del esqueleto, no un error.
- **Fuente etiquetada**: cada aviso dice «por valoración» en el título
  (`valuation_alert_copy.py`, es/en) para no confundirlo con el aviso DCA
  («por DCA»). Son dos proveedores distintos sobre la misma costura; la UI
  debe etiquetar cada aviso con su fuente.

El estado vive en `valuation_level_states` (migración 0161): una fila por
(tenant, símbolo) con el último nivel, el margen y el valor justo que lo
produjo. Los tickers que dejan de seguirse se borran, como en el DCA.

## Cableado

- Pasada diaria del scheduler (`workers/dramatiq_app.py`, `_run_dca_evaluation`):
  tras `evaluate_watchlist` (DCA) corre `evaluate_valuation_levels` en el
  mismo recorrido. Es best-effort: un fallo de valoración deja
  `summary["valuation_levels"] = {"status": "error"}` y no tumba la pasada DCA.
- Flags: `VALUATION_ALERTS_ENABLED=false` por defecto (se sigue evaluando y
  guardando estado; solo se callan los avisos) y `VALUATION_ALERT_CHANNELS`
  (por defecto `in_app`).
- Envío: `NotificationService` tras el commit, como el DCA; el texto sale de
  `valuation_alert_copy.py` (es/en, con el idioma guardado del usuario).
  La plantilla de correo propia está cableada en
  `NotificationService._email_content` (rama `valuation_level` con
  `metadata_["valuation"]`, como `dca_level` con `metadata_["dca"]`): sin
  ella el correo caería a la plantilla genérica.
- Opt-in por canal: `valuation_level` es la categoría `valuation_levels`
  (`outbound_alerts.event_type`, `EVENT_TYPES` y `OutboundEventType` en
  `api/routes/alerts.py`): el usuario la enciende/apaga en Telegram, correo
  y push como cualquier otro tipo, con su etiqueta en
  `alerts.push.types.valuationLevels` (es/en) y su hueco en
  `dispatch_pending` (el repaso periódico la vuelve a despachar con opt-in).
  Sin categoría propia, las preferencias por usuario no se le aplicaban
  (solo llegaban los canales base de `VALUATION_ALERT_CHANNELS`).

## Ficheros

- `data-engine/app/services/valuation_level_provider.py` — proveedor + regla.
- `data-engine/app/services/valuation_alert_copy.py` — textos es/en.
- `data-engine/app/services/valuation_level_service.py` — pasada + estado + envío.
- `data-engine/app/models/entities.py` (`ValuationLevelState`) + migración `0161`.
- `data-engine/app/core/config.py` — flags `VALUATION_ALERTS_ENABLED[_CHANNELS]`.
- `data-engine/app/workers/dramatiq_app.py` — gancho en la pasada diaria.
- `data-engine/app/services/outbound_alerts.py` — categoría
  `valuation_levels` (`EVENT_TYPES`, `event_type`, `dispatch_pending`).
- `data-engine/app/api/routes/alerts.py` — `OutboundEventType` con
  `valuation_levels` (las listas de preferencias lo exponen).
- `data-engine/app/services/notification_service.py` — plantilla de correo
  propia en `_email_content`.
- Frontend: `lib/alerts/push-event-types.ts`,
  `lib/alerts/push-type-labels.ts`, `components/alerts/PushNotifications.tsx`,
  `lib/i18n/messages/{es,en}/alerts.json` (`valuationLevels`,
  `en.compact.json` regenerado con `scripts/i18n-compact-en.mjs`) y la guarda
  `scripts/alerts-push-type-labels-guard.test.ts`.
- Tests: `tests/test_valuation_level_provider.py`,
  `tests/test_valuation_alert_copy.py`, `tests/test_valuation_level_service.py`,
  `tests/test_0161_valuation_level_migration.py`.
- Mutación: `scripts/mutation/run_mutmut.py` (`valuation_level_provider`).

## Pendiente (fase 2)

- Badge «nivel por valoración» en watchlist/ficha reutilizando
  `HoldingSignals.tsx` / `FairValueCard.tsx`, con textos en `lib/i18n/messages/`
  y `en.compact.json` regenerado con los scripts (nunca a mano).
- Lectura del nivel por valoración en Cerebro/cartera/inicio (hoy solo hay
  lectura DCA en `dca_level_reader.py`).
- Revisión de umbrales tras uso real (ver arriba).
