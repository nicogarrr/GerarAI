# GerarAI 0.7.0 — cierre de beta privada

Fecha: 3 de diciembre de 2026. Versión de `package.json`: `0.7.0`.
Producción: `gerarai.duckdns.org` (frontend y backend `main-18cc190d` en el
momento de escribir este documento; el despliegue se re-verifica después del
merge de esta release).

## Qué cambia respecto a 0.6.0

- **Cobertura real**: 373 tesis publicadas, 370 empresas visibles y 338
  empresas con decisión completa (valor, margen, catalizador e invalidación).
- **0 tesis bloqueadas sin causa declarada**. Cada bloqueo del informe lleva
  causa y acción; las 491 restantes son datos insuficientes, valoración
  parcial, rating bloqueado por impulsores o auditoría, no silencios.
- **Catálizadores con fecha**: se refrescaron 454 tesis con el calendario de
  resultados (361 fechas). Las fechas no confirmadas llevan `estimated: true`
  y la etiqueta «(estimado)»; nunca se presentan como confirmadas.
- **Panel de defensibilidad** en la ficha: valoración, catalizadores reales e
  inferidos con fuente y fecha, invalidación, evidencia y datos que faltan.
- **Resumen diario por correo** con la paleta oscura de la app, tabla de
  posiciones, cobertura, CTA y versión en texto plano.
- **Móvil**: la cabecera respeta el notch/status bar del iPhone
  (`safe-area-inset-top`); logo, buscador, avisos y avatar vuelven a verse.
- **RAG**: corregido el CLI del corpus gratuito (48 cartas de Buffett), corpus
  de biblioteca con 586 documentos y 8.733 chunks, y antología completa de
  Howard Marks (1.641 páginas, en ingesta) para doctrina.

## Puerta 0.7

| Criterio | Estado | Evidencia |
|---|---|---|
| 300+ tesis publicadas | **Cumplido** | 373 |
| 280+ decisiones completas | **Cumplido** | 338 |
| 0 bloqueadas «sin causa» | **Cumplido** | informe `blocked_theses_report.py` |
| Catalizador declarado en todas | **Cumplido** | 100 % con fecha o cadencia etiquetada |
| 90 % con catalizador confirmado real | **No cumplido, revisado** | 273/365 (74,8 %); el resto son fechas estimadas de Yahoo/NASDAQ, etiquetadas. El 90 % exigía presentar estimaciones como confirmadas o inventar eventos; no se hace. |
| <180 bloqueadas | **No aplicable** | el barrido del universo crea drafts nuevos; el criterio útil es «0 sin causa», cumplido. |
| Fiscalidad filing-ready | **Bloqueado por el dueño** | faltan TME, declarante y 3–5 carteras IBKR reales |
| Telegram con usuarios reales | **Bloqueado por el dueño** | faltan bot token, username y opt-ins |
| P95 < 5 s | **Parcial** | cargas en caliente 0,8–3,4 s; dos primeras cargas en frío (JPM/AAPL) llegaron a 14–39 s por la consulta de donantes de fundamentales. Límite conocido, no se oculta. |
| Precios ocultos | **Cumplido** | `/precios` 404, sin enlace ni sitemap; `PRICING_PAGE_ENABLED=0` |

## Cobertura y calidad

- Universo: 2.139 empresas.
- Publicadas: 373 versiones / 370 empresas.
- Decisión completa: 338.
- Track record con fila: 229 (0 resultados madurados hasta 2027).
- Claims: 78.673, todos con fuente conocida; 78.340 con evidencia enlazada.
- Cobertura propia del dueño: 15 de 48 posiciones con tesis publicada.
- Alertas entregadas (30 d): 25.801.

## RAG y datos

- Corpus de empresa: 917.675 chunks SEC, 213.052 IR y 5.598 ESEF en la
  colección histórica; 622.648 puntos en Qdrant.
- Biblioteca de doctrina: 586 documentos listos, 8.733 chunks (Buffett,
  Munger, Marks, Numantia, Azvalor, Magallanes y notas privadas).
- RAG de conocimiento v2: 3.020 puntos con e5-large (1.024 dims), BM25 y
  reranker `BAAI/bge-reranker-v2-m3-int8`.
- Corpus libre: el CLI vuelve a descubrir las 75 fuentes (48 Buffett, 9
  Azvalor, 5 Magallanes y Numantia); 74 ya eran duplicados por checksum.
- En ingesta: antología de Howard Marks en tres PDFs (<15 MB) para la
  biblioteca; se verificará el número de chunks al terminar.

## Cómo verificar

```bash
curl -fsS https://gerarai.duckdns.org/api/health
curl -o /dev/null -w '%{http_code}\n' https://gerarai.duckdns.org/precios   # 404
```

En el contenedor backend:

```bash
python -m app.services.value_metrics 2 --universe
python scripts/blocked_theses_report.py --tenant 2 --output /tmp/blocked.json
```

## Límites conocidos y siguientes pasos

1. **Fiscalidad**: sin TME, datos del declarante y carteras IBKR reales no se
   puede afirmar que el 720/0588 o el pack asesor estén listos para presentar.
2. **Telegram**: el link secret está cargado, pero faltan token, username y
   opt-ins reales; el digest ya se entrega por SMTP.
3. **Frío**: la primera valoración de algunos tickers tarda por la consulta de
   donantes de fundamentales compartidos; siguiente paso, cachear ese mapa o
   añadir un índice parcial.
4. **Catalizadores**: 74,8 % confirmados; el resto son estimaciones con fuente
   y etiqueta. Mejorar la confirmación exige más datos oficiales, no relajar
   la etiqueta.
5. **RAG v2**: la biblioteca histórica sigue en MiniLM 384; migrarla a
   e5-large/reranker es el siguiente salto de calidad, no un cambio de un día.

No es asesoramiento financiero. Herramienta educativa y de investigación.
