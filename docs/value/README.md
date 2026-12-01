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
sea comparable en el tiempo.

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
