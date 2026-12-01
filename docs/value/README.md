# Valor por usuario: cómo medimos si GerarAI merece pagarse

Este documento define una forma repetible de responder una pregunta incómoda:
**¿cuánto valor marginal recibe un usuario real por usar GerarAI, por encima de
lo que ya obtiene gratis en Yahoo Finance, Investing.com o su bróker?**

No mide funciones ni líneas de código. Mide decisiones, tiempo y errores
evitados. La unidad de trabajo es el **céntimo de valor marginal por sesión** y
el **euro por usuario activo al mes**.

## 1. La fórmula

```
valor_mensual = valor_de_decisión + tiempo_ahorrado + pérdidas_evitadas
                − fricción − precio
```

Cada término se calcula con supuestos explícitos y conservadores:

| Término | Fórmula | Por qué |
|---|---|---|
| Decisión | `capital × exceso_anual × atribución / 12` | Solo cuenta la parte de la mejora que la app causó de verdad |
| Tiempo | `horas_ahorradas × valor_hora × preparación` | El tiempo solo vale si la app permite decidir, no si solo entretiene |
| Pérdidas evitadas | `capital_en_riesgo × probabilidad × tamaño_pérdida × lift / 12` | Una alerta que evita un 10 % de caída vale más que cien gráficos |
| Fricción | errores, pantallas vacías, esperas, datos que hay que reconstruir | Resta; no se ignora |
| Precio | cuota mensual | Lo que el usuario paga |

`preparación` es la fracción de la promesa que la app cumple hoy: si solo el
0,1 % del universo tiene tesis visible, el tiempo ahorrado se multiplica por
0,001, no por 1.

## 2. El scorecard (0–100)

Seis dimensiones, con pesos decididos por impacto en la decisión:

| Dimensión | Peso | Qué mide | Fuente |
|---|---:|---|---|
| Cobertura | 20 | % del universo con análisis visible y fresco | BD |
| Decisión | 25 | % con veredicto, valor esperado, margen, catalizadores y reglas de invalidación | BD |
| Confianza | 20 | % de afirmaciones con fuente y fecha; datos caducados declarados; contradicciones | BD + QA |
| Acción | 15 | alertas entregadas, cartera integrada, exportar y compartir | BD + producto |
| Aprendizaje | 10 | track record y cambios de tesis revisados | BD |
| Experiencia | 10 | latencia, tasa de error y móvil | QA + medición |

El score no sustituye al juicio: sirve para ver qué palanca mueve más el valor.
Un score alto con cobertura baja es una app fiable pero vacía; un score alto con
confianza baja es una app que se usa una vez.

## 3. Cómo se recogen los datos

Los números de universo salen de Postgres (solo lectura). Ejemplo:

```sql
select count(*) from companies;
select count(distinct company_id) from thesis_versions where status = 'published';
select status, count(*) from thesis_versions group by status;
select count(*) from claims;
select count(*) from alert_deliveries where created_at > now() - interval '30 days';
```

Los de experiencia salen de una pasada de QA con Playwright (latencia, errores,
móvil). Se guardan en `docs/value/metrics-<fecha>.json` para que el scorecard

### 3.1 Valor fiscal [estimado]

El bloque opcional `taxes` del JSON mide el valor del motor fiscal (DeclaRenta)
en €/año. **[estimado]: no entra en la nota 0-100 ni en los totales €/mes
hasta que Nico apruebe su inclusión.** Solo van en firme las partes con datos
reales; el resto lleva supuestos visibles en `taxes.assumptions` (gestoría
evítada 60 €/año, 15 min por flag a 25 €/h, multa esperada 720 de 1.500 € con
5 % de probabilidad de omisión; valores por defecto conservadores que el JSON
puede sobrescribir).

| Entrada | Origen | Firme o estimada |
|---|---|---|
| `double_tax_deduction_eur_year` | Σ `total_deduction_base` de los informes con `status=calculada_con_tme_manual` | Firme |
| `excess_reclaimable_eur_year` | Σ `excess_reclaimable_base` > 0 por país | Firme |
| `manual_review_flags` | nº de flags (país desconocido, FX ausente, pago especial, coste cero, lote anulado) | Firme (conteo), su coste en € es estimado |
| `reports_complete` | informes persistidos sin revisión pendiente | Firme (conteo), el € de gestoría es estimado |
| `modelo720_drafts_above_threshold` | borradores 720 generados con umbral superado | Firme (conteo), la sanción evitada es estimada |

La deducción y el exceso reclamable no se guardan en tabla: se recomputan de
forma determinista desde el informe persistido (`tax_reports`) con la misma
capa de filing que sirve la API, sin escribir nada. Los conteos sí salen de
Postgres (solo lectura):

```sql
select fiscal_year, count(*) from tax_reports group by fiscal_year;
select fiscal_year, jsonb_array_length(realized::jsonb) as ventas
  from tax_reports;
```

Los flags se cuentan sobre el informe servido por `GET /api/taxes/report/{year}`
(sección de doble imposición y avisos), que es lo que ve el usuario.
sea comparable en el tiempo.

### 3.1 Cobertura propia (por usuario, al entrar)

La cobertura del universo (arriba) responde «¿cuántas empresas tienen análisis?».
La cobertura propia responde la pregunta del usuario: **¿qué parte de lo que ya
tengo (cartera + watchlist) muestra una tesis publicada en mi cuenta al entrar?**

```
cobertura_propia = valores_con_tesis_publicada_en_mi_tenant / valores_en_cartera_o_watchlist
```

- Valores = empresas distintas con posición abierta (`quantity <> 0`) o en
  `watch_items` (por ticker). Una empresa en ambas cuenta una vez.
- «Con tesis publicada» = existe `thesis_versions.status = 'published'` con el
  mismo `tenant_id` del usuario (las tesis están aisladas por tenant). Las
  `final` pendientes de aprobación NO cuentan.
- Se mide **al entrar**: tras la importación inicial, antes de generar nada. No
  se generan ni se cambian tesis para mejorar la cifra.
- Sin valores (`holdings_total = 0`) no hay cobertura: se informa «sin medir»,
  nunca 0 %. No entra en el score 0–100 (no cambia el baseline); se publica
  aparte en el JSON y en `docs/value/series.json`.

Campos en `metrics-AAAA-MM-DD.json`: `tenant.new_user` y `tenant.owner`, cada uno
con `holdings_total` y `holdings_with_published_thesis`.

```sql
with held as (
  select company_id from positions where tenant_id = :t and quantity <> 0
  union
  select c.id from watch_items w join companies c on upper(c.ticker) = upper(w.symbol) where w.tenant_id = :t
)
select count(*) as holdings_total,
       count(*) filter (where exists (
         select 1 from thesis_versions v
         where v.tenant_id = :t and v.company_id = held.company_id and v.status = 'published'
       )) as holdings_with_published_thesis
from held;
```

La consulta no se ha ejecutado contra Postgres de producción: valida los
nombres de tabla/columna con el esquema (`data-engine/app/models/entities.py`)
antes de automatizarla.

## 4. Baseline 2026-12-01

Los datos reales de producción ese día:

- 2.138 empresas, todas con sector e industria.
- 16.414 versiones de tesis: 8.129 `insufficient_data`, 7.333 `draft`,
  803 `final`, 143 `draft_failed_audit`, **4 `published`**.
- Solo **2 empresas** (AAPL y META) tienen una tesis publicada en todo el
  sistema, y **un usuario nuevo ve 0**: las tesis están aisladas por tenant.
- 803 tesis `final` repartidas en **214 empresas** esperan aprobación humana;
  519 de ellas viven en el tenant principal.
- 72.813 claims, 23.684 cambios de tesis y 30.487 revisiones abiertas.
- 24.237 alertas entregadas en los últimos 30 días.
- 226 documentos en la biblioteca y 21 tenants.

Lectura: la app **produce** muchísimo análisis, pero **publica** casi nada y lo
publicado **no se comparte** entre tenants. El valor no está atrapado solo en
la cola de revisión: está atrapado en una arquitectura que obliga a cada
usuario nuevo a regenerar lo que ya existe.

### 4.1 El problema de los 161 segundos

Con una cuenta nueva (tenant 41), abrir la pestaña Tesis de AAPL muestra
«Generando… Fase 7 de 8» y «0 versiones de tesis». El primer análisis tarda
más de 161 segundos y puede terminar en `insufficient_data`. Un usuario que
llega desde una landing y espera dos minutos y medio sin ver nada no vuelve.

### 4.2 La capa que falta

La investigación sobre empresas públicas no es un dato privado del tenant. Si
las tesis publicadas (y las `final` aprobadas) fueran una **capa de research
compartida**, un usuario nuevo vería AAPL al instante y el coste de generar
21 veces la misma tesis desaparecería. La cartera, la watchlist, las notas y
las alertas seguirían siendo privadas. Es la palanca de valor más grande que
existe hoy, y no requiere generar ni un dato nuevo: requiere dejar de aislar
lo que ya está aprobado.

Los hechos financieros tienen el mismo problema: la cuenta nueva tiene 1.413
hechos, el tenant principal 1,75 millones y el sistema 23 millones, porque los
mismos datos públicos se duplican por tenant. AAPL no está bloqueada porque
falte el dato: está bloqueada porque el tenant nuevo no lo tiene.

### 4.3 Dos lentes de valor (no confundirlas)

Hay dos formas legítimas de medir y conviene no mezclarlas:

| Lente | Qué mide | Baseline | Uso |
|---|---|---|---|
| **Marginal de decisión** (este scorecard) | Lo que la app añade *por encima* de Yahoo/Investing/bróker, para un usuario nuevo de 10.000 € y 8 sesiones/mes | **0,20 €/mes · 2,5 céntimos/sesión** | Priorizar producto: si no mueve esto, es escaparate |
| **Total percibido** (auditoría de monetización) | Lo que un inversor de 30.000 € y 12 sesiones/mes valora del paquete completo, incluida la información | **~8 €/mes · 67 céntimos/sesión** | Calibrar precio y propuesta comercial |

La diferencia entre ambas lentes es el **valor de escaparate**: precios,
noticias, calendarios, consenso, 13F e insiders. Es real, pero se sustituye
gratis en 3–5 webs; no sostiene una suscripción de 15 €/mes. El núcleo
defendible es la decisión, la memoria de research y la fiscalidad española.

La auditoría de monetización fija la disposición a pagar en **4/10** y un techo
de **5 €/mes hoy** (7 € con tesis publicable y digest; 9–12 € con track record,
fiscalidad filing-ready y alertas multicanal). No hay página de precio, ni
paywall, ni límites comerciales: todo es gratis.

### 4.4 Lo que hoy es escaparate vacío

La auditoría de producto encontró módulos que se venden como operativos y no
lo están:

- **ProPicks:** «sin selección publicada», 0 propuestas, sin backtest.
- **Cuellos de botella:** 0 de 6 temas con datos.
- **Biblioteca:** 0 documentos y 0 colecciones para un usuario nuevo.
- **Alertas:** email opt-in apagado por defecto; push «no activado»; Telegram
  «sin configurar»; DCA «desactivado en el servidor».
- **TWR:** un 119,4 % «indicativo» con pesos actuales y sin flujos reales; el
  número grande invita a malinterpretarlo.
- **Compartir:** solo PDF/Markdown; no hay enlace revocable.

Quitar estos módulos del escaparate o etiquetarlos «en construcción» sube la
confianza más que añadir otro panel.

El cálculo con supuestos conservadores (10.000 € de cartera, 1 pp de exceso
anual, 20 % de atribución, 2 h/mes ahorradas a 25 €/h, 8 sesiones/mes) da un
valor marginal de **céntimos por sesión**, no euros. El scorecard lo desglosa y
el script `scripts/value-scorecard.mjs` lo recalcula.

## 5. Qué mueve la aguja

Por orden de impacto medido, no de gusto:

1. **Publicar la cola `final`** (214 empresas, incluidas las grandes). Pasar de
   2 a 214 empresas visibles multiplica la cobertura por 100 y es la palanca
   más barata: el análisis ya existe.
2. **Convertir la tesis en una decisión**: veredicto, valor esperado, margen,
   catalizadores y reglas de invalidación en una tarjeta. Sin esto, el usuario
   tiene que sintetizar y el tiempo ahorrado se desploma.
3. **Cerrar el bucle de vigilancia**: que las reglas de invalidación generen
   alertas que el usuario entienda y pueda actuar. Ya hay motor; falta la
   conexión con la tesis visible.
4. **Cobertura de datos**: símbolo de listado, industria y comparables. Es
   habilitador, no producto.
5. **Biblioteca y compartir**: retención y distribución. Sube el valor percibido
   y el boca a boca, pero no sustituye a las cuatro anteriores.

## 6. Regla de decisión

Una función solo entra en el roadmap si mueve al menos una de estas tres:

- **+5 puntos de cobertura** del universo visible.
- **+10 puntos de decisión** (más nombres con veredicto y reglas).
- **−20 % de tiempo hasta la decisión** o **−1 punto de tasa de error**.

Si no mueve ninguna, es decoración. Se puede hacer, pero no se llama valor.

## 7. Límites

- El modelo no es una promesa de rentabilidad. Es una forma de comparar
  palancas y evitar autoengaño.
- Los supuestos de atribución y de pérdida evitada son los más sensibles: se
  publican siempre junto al resultado.
- El scorecard no mide reputación ni marca. Un producto puede tener score alto y
  no venderse; eso se arregla con distribución, no con más análisis.
