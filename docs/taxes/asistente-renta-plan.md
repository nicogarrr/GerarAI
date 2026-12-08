# Asistente de la renta en /taxes: inventario y plan por PR

Fecha: 8 dic 2026. Actualizado sobre main 5f036a48 (antes 856c3fd7): las piezas A a E del plan ya están en main. Solo lectura del repo; no se ejecutó nada en prod, no se usaron datos reales ni de ningún usuario.

**Aviso (debe verse en la UI del asistente):** orientativo, no es asesoramiento fiscal ni una declaración lista para presentar. Hay que contrastarlo con el borrador de la AEAT y, si hay dudas, con un asesor colegiado. El asistente no presenta nada ante la AEAT ni actúa en nombre del usuario.

Etiquetas: [leído] visto en el código de main; [sin verificar] no comprobado; [estimación] mía, no medida.

## 1. Qué hay hoy [leído en main 5f036a48]

La ruta es `/taxes` (no `/impuestos`): `app/(root)/taxes/page.tsx` (137 líneas), `taxes/cosecha/page.tsx` (86). Componentes: `components/taxes/TaxesView.tsx` (824), `FilingSections.tsx` (709), `TaxHarvestView.tsx` (284), `TmePreviewForm.tsx` (64), `TaxAssistant.tsx` (222) y `FiscalNotice.tsx` (19). Doc previa: `docs/declarenta-tax-integration.md`.

API (`data-engine/app/api/routes/taxes.py`, 207 líneas): GET harvest/{año}, GET report/{año}, GET report/{año}/advisor-pack, GET holdings, POST report/{año}/regenerate, GET modelo720/{año}/thresholds, GET modelo720/{año}/file, POST report/{año}/preview (TME manual, no persiste), GET/PUT declarant y GET assistant/{año} (`tax_assistant_service.py`, 257 líneas: pasos de solo lectura, cola de avisos manuales `review_queue`, `guide_720`).

Servicios (líneas): `tax_report_service.py` 1.799 (FIFO, regla de 2 meses, dividendos, retenciones, FX BCE), `tax_irpf_filing.py` 1.069 (casillas Modelo 100, escala del ahorro, doble imposición art. 80, compensación de pérdidas, intereses 0027), `tax_modelo720_service.py` 940 y `tax_modelo720_file.py` 599 (umbrales y fichero 720), `tax_harvest_service.py` 480, `tax_advisor_export.py` 241, `tax_declarant_service.py` 252, versionado y huella del informe.

Entrada IBKR [leído]: `broker_import/ibkr_activity.py` (CSV de actividad), `ibkr_import_service.py`, `ibkr_connection_service.py` (Flex por tenant, con tests de sync y reintentos).

Tests [leído, conteo de `def test_` por grep]: 446 `def test_` en 50 ficheros (`test_tax_*`, `test_taxes_*` y `test_mutation_gaps_{tax,irpf,modelo720}*`, medido sobre main 5f036a48), más 63 ficheros `test_ibkr_*`; en el front, `tests/unit/taxes/tax-assistant.test.tsx`, `tax-page.test.tsx` y `fiscal-notice.test.tsx`. La cifra depende del patrón de ficheros: solo con `test_tax_*` y `test_taxes_*` salen 334 en 38 ficheros. No he ejecutado la suite fiscal en este paso [sin verificar].

Flags: no encontré ningún flag específico de impuestos en `config.py` ni en `lib` [leído por grep; sin verificar que no exista en otro sitio]. Alembic: head único `0165_market_bars.py` (0164 `strategy_lab_verdicts`); ninguna pieza del asistente necesitó migración.

## 2. Límites actuales para una renta completa [leído]

1. Casillas del Modelo 100 solo para Renta 2025 (`CASILLAS_YEARS = {2025}`); otros años devuelven "no disponible" sin números.
2. Solo acciones/ETF cotizados. Opciones, cripto y fondos no entran; ventas de otros activos no están cubiertas.
3. Modelo 721 (cripto en el extranjero): no existe; solo aparece el texto en un regex del chat. Un aviso de 721 solo tiene sentido si hay cripto, y IBKR no lo trae por defecto [sin verificar con datos reales].
4. Modelo 720: umbrales y fichero existen y el asistente ya trae `guide_720` (plazo, custodia, 721 solo como aviso no evaluado) [leído]. Sin verificar si cubre "primer año / variación >20.000 €".
5. El recorrido de pasos existe como solo lectura (`GET /assistant/{año}` y `TaxAssistant.tsx`); falta que "copiar casillas" y el contraste con el borrador sean accionables [sin verificar a fondo].
6. Revisiones manuales (país desconocido, FX ausente, pago especial, coste cero) bloquean totales parciales; la cola de avisos con motivo existe (`review_queue`, UI incluida); no hay resolución guiada con ejemplo por caso.
7. No hay contraste con el borrador de la AEAT (requiere datos reales del usuario; no se hace sin ellos).
8. Casos del upstream sin cubrir según el todo `todo-01M3KKZF3VKTHQ9T4GZ7Z2TKFQ`: dividendos especiales (REIT, retorno de capital, payment in lieu), préstamo de acciones [sin verificar cuáles ya tienen test].
9. Sin PDF/resumen de la declaración para el asesor propio del asistente (existe advisor-pack) [sin verificar su contenido].

## 3. Plan por PR (tamaño [estimación]; S <150 líneas, M 150-500, L >500)

Estado en main 5f036a48 [leído en el historial de git de `taxes.py`, `tax_assistant_service.py` y `components/taxes`]:

| PR | Contenido | Estado | Migración |
|---|---|---|---|
| A | Aviso fiscal fijo y visible en `/taxes` | HECHO (`64a6a7e74`, `FiscalNotice.tsx`) | no |
| B | `GET /api/taxes/assistant/{año}`: pasos de solo lectura | HECHO (`2321de274`, `adf9f1ad5`, `2cbcbdf85`) | no |
| C | UI del asistente en `/taxes` | HECHO (`234f4d35b`, `TaxAssistant.tsx`, códigos i18n es/en) | no |
| D | Cola de avisos manuales con motivo | HECHO (`07ff9666e`, `9317fd01f`, `25f283993`) | no |
| E | Aviso 720 guiado (plazo, custodia); 721 solo aviso | HECHO (`4cb99c92e`, `d162f272f`) | no |
| F | Casillas Renta 2024 (o la próxima) tras verificar la orden ministerial; sin copiar casillas de otro año | PENDIENTE, bloqueada hasta verificar la fuente oficial (`CASILLAS_YEARS = {2025}`) | no |
| G | Casos especiales del upstream (REIT, retorno de capital, payment in lieu, préstamo) con tests y como aviso si no se calcula | PENDIENTE, L, dividir por caso | no |
| H | Contraste con borrador AEAT: solo con datos reales aportados por el usuario | PENDIENTE, bloqueada por datos | no |

Orden de lo que queda: G por caso (el más independiente), luego F cuando haya fuente oficial, y H solo con datos del usuario. Si alguna PR necesitara guardar estado del asistente, sería una tabla nueva con una sola migración encadenada tras 0165 (un solo head); por ahora ninguna la necesita.

## 4. No hecho ni verificado

Ejecución de la suite fiscal; contenido real de advisor-pack; flags en prod; si IBKR Flex trae cripto o préstamo de valores; Renta 2024/2026 y sus casillas; comparación con el borrador de la AEAT (no hay datos reales a mano). Nada se ha hecho a nombre de Nico ni se ha tocado producción.
