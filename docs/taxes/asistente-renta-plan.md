# Asistente de la renta en /taxes: inventario y plan por PR

Fecha: 8 dic 2026. Base: main 856c3fd7. Solo lectura del repo; no se ejecutó nada en prod, no se usaron datos reales ni de ningún usuario.

**Aviso (debe verse en la UI del asistente):** orientativo, no es asesoramiento fiscal ni una declaración lista para presentar. Hay que contrastarlo con el borrador de la AEAT y, si hay dudas, con un asesor colegiado. El asistente no presenta nada ante la AEAT ni actúa en nombre del usuario.

Etiquetas: [leído] visto en el código de main; [sin verificar] no comprobado; [estimación] mía, no medida.

## 1. Qué hay hoy [leído]

La ruta es `/taxes` (no `/impuestos`): `app/(root)/taxes/page.tsx` (130 líneas), `taxes/cosecha/page.tsx` (86). Componentes: `components/taxes/TaxesView.tsx` (824), `FilingSections.tsx` (709), `TaxHarvestView.tsx` (284), `TmePreviewForm.tsx` (64). Doc previa: `docs/declarenta-tax-integration.md`.

API (`data-engine/app/api/routes/taxes.py`, 187 líneas): GET harvest/{año}, GET report/{año}, GET report/{año}/advisor-pack, GET holdings, POST report/{año}/regenerate, GET modelo720/{año}/thresholds, GET modelo720/{año}/file, POST report/{año}/preview (TME manual, no persiste), GET/PUT declarant.

Servicios (líneas): `tax_report_service.py` 1.799 (FIFO, regla de 2 meses, dividendos, retenciones, FX BCE), `tax_irpf_filing.py` 1.069 (casillas Modelo 100, escala del ahorro, doble imposición art. 80, compensación de pérdidas, intereses 0027), `tax_modelo720_service.py` 940 y `tax_modelo720_file.py` 599 (umbrales y fichero 720), `tax_harvest_service.py` 480, `tax_advisor_export.py` 241, `tax_declarant_service.py` 252, versionado y huella del informe.

Entrada IBKR [leído]: `broker_import/ibkr_activity.py` (CSV de actividad), `ibkr_import_service.py`, `ibkr_connection_service.py` (Flex por tenant, con tests de sync y reintentos).

Tests [leído, conteo de `def test_` por grep]: 476 en los ficheros `test_tax_*`, `test_taxes_*` y `test_mutation_gaps_{tax,irpf,modelo720}*`, más ~100 ficheros `test_ibkr_*`. No he ejecutado la suite fiscal en este paso [sin verificar].

Flags: no encontré ningún flag específico de impuestos en `config.py` ni en `lib` [leído por grep; sin verificar que no exista en otro sitio]. Alembic: último `0163_fcc_filings.py`; HistData reserva 0164.

## 2. Límites actuales para una renta completa [leído]

1. Casillas del Modelo 100 solo para Renta 2025 (`CASILLAS_YEARS = {2025}`); otros años devuelven "no disponible" sin números.
2. Solo acciones/ETF cotizados. Opciones, cripto y fondos no entran; ventas de otros activos no están cubiertas.
3. Modelo 721 (cripto en el extranjero): no existe; solo aparece el texto en un regex del chat. Un aviso de 721 solo tiene sentido si hay cripto, y IBKR no lo trae por defecto [sin verificar con datos reales].
4. Modelo 720: umbrales y fichero existen; falta ligarlo a un recorrido guiado y al aviso de "primer año / variación >20.000 €" [sin verificar si ya cubierto en el servicio].
5. No hay recorrido de asistente: el usuario ve secciones y tablas, no pasos ("1. Importa Flex, 2. Revisa avisos, 3. Copia estas casillas, 4. Contrasta con el borrador").
6. Revisiones manuales (país desconocido, FX ausente, pago especial, coste cero) bloquean totales parciales; no hay cola de resolución con ejemplo por caso.
7. No hay contraste con el borrador de la AEAT (requiere datos reales del usuario; no se hace sin ellos).
8. Casos del upstream sin cubrir según el todo `todo-01M3KKZF3VKTHQ9T4GZ7Z2TKFQ`: dividendos especiales (REIT, retorno de capital, payment in lieu), préstamo de acciones [sin verificar cuáles ya tienen test].
9. Sin PDF/resumen de la declaración para el asesor propio del asistente (existe advisor-pack) [sin verificar su contenido].

## 3. Plan por PR (tamaño [estimación]; S <150 líneas, M 150-500, L >500)

| PR | Contenido | Tamaño | Migración |
|---|---|---|---|
| A | Aviso fiscal fijo y visible en `/taxes` y en el asistente (texto único, i18n es/en, test de que aparece) | S | no |
| B | Endpoint `GET /api/taxes/assistant/{año}`: lista de pasos con estado (datos IBKR importados, avisos pendientes, casillas listas, 720 aplica) calculada del informe existente, solo lectura, sin cifras nuevas | M | no |
| C | UI del asistente en `/taxes`: pasos B, copiar casillas, revisión de avisos; sin cálculo nuevo en el front | M-L | no |
| D | Cola de avisos manuales con motivo y qué dato falta (país, FX, coste cero), reutilizando los flags actuales | M | no |
| E | Aviso 720 guiado (umbral, custodia extranjera IBKR, fecha límite 31 mar) sobre `tax_modelo720_service`; 721 solo como aviso condicionado a cripto declarada | M | no |
| F | Casillas Renta 2024 (o la próxima) tras verificar la orden ministerial; sin copiar casillas de otro año | M, bloqueada hasta verificar la fuente oficial | no |
| G | Casos especiales del upstream (REIT, retorno de capital, payment in lieu, préstamo) con tests y como aviso si no se calcula | L, dividir por caso | no |
| H | Contraste con borrador AEAT: solo con datos reales aportados por el usuario | S-M, bloqueada por datos | no |

Orden sugerido: A, B, C, D, E. F-H dependen de fuentes o datos que no tengo. Si alguna PR necesitara guardar estado del asistente, sería una tabla nueva con una sola migración encadenada tras 0164 (un solo head); por ahora ninguna la necesita.

## 4. No hecho ni verificado

Ejecución de la suite fiscal; contenido real de advisor-pack; flags en prod; si IBKR Flex trae cripto o préstamo de valores; Renta 2024/2026 y sus casillas; comparación con el borrador de la AEAT (no hay datos reales a mano). Nada se ha hecho a nombre de Nico ni se ha tocado producción.
