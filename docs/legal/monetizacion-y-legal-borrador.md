# Monetización y marco legal — borrador preparado para dictamen

**Estado:** borrador de trabajo (2026-12-12), **no asesoramiento legal
definitivo**. Nada de esto autoriza cobrar: el cobro sigue apagado
(`BILLING_ENABLED` sin activar, `/precios` apagada) hasta que el titular
decida, firme lo que haya que firmar y un profesional valide estos textos.
Base: informe competencia España y auditoría v1.5 (2026-12-12).

## 1. Modelo comercial preparado

| Plan | Precio (sin IVA) | Qué concede (límites en `lib/billing/plans.ts`) |
|---|---|---|
| Gratis | 0 € | Fichas con fuente, biblioteca pública, cartera demo, watchlist, alertas in-app |
| Núcleo | 9,99 €/mes o 99 €/año | Tesis viva con cita exacta, cartera reconciliada, fiscal ES (IRPF/720), alertas email/Telegram, hasta 3 carteras |
| Pro | 19,99 €/mes o 199 €/año | Todo Núcleo + Cerebro/expertos con fuentes, exportaciones e histórico completo, hasta 10 carteras |

- Pago con Stripe Checkout, portal de cliente para tarjeta/facturas/
  cancelación, Stripe Tax para IVA. GerarAI no recibe ni guarda tarjetas.
- Sin permanencia; cancelación conserva el plan hasta fin de periodo pagado.
- Fundador beta (7,99 € bloqueado) es decisión comercial pendiente, no
  está en código: se haría con cupón/promoción de Stripe si se aprueba.

## 2. Riesgo MiFID / MAR (el nº 1, para dictamen escrito)

Tres cajas según el informe de competencia:

1. **Información general / herramienta** — libre. GerarAI debe vivir aquí:
   investigación con fuentes, opciones y riesgos, sin imperativo
   personalizado («compra/vende tú»).
2. **Recomendación al público** (MAR art. 20) — presentación objetiva,
   autor, fecha, fuentes, conflictos. ProPicks y un DCF publicado pueden
   caer aquí: revisar cada superficie antes de cobrar por ella.
3. **Asesoramiento personalizado** (MiFID, reservado a autorizados CNMV) —
   un Cerebro que «recomienda usando tu cartera» como idóneo para ese
   usuario puede ser esto; el descargo no cura la sustancia.

Reglas de producto ya aplicadas y a mantener: descargo «investigación, no
asesoramiento financiero, no promete rentabilidad» en precios, términos y
pie; decisiones siempre del usuario; sin promesas de rentabilidad ni
titulares tipo «bate al mercado» (test lo impide en precios).

**Preguntas para el dictamen:** ¿la tesis viva con peso en cartera es caja
1 o 3? ¿ProPicks se apaga, se reformula a caja 2 o se asume el riesgo?
¿El Cerebro puede ordenar opciones por exposición sin recomendar? ¿Qué
texto exacto de descargo y qué fricción (aceptación expresa) hacen falta?

## 3. RGPD / LSSI / consumo (borradores en la app)

- `/privacidad`: responsable, datos, bases jurídicas, subprocesadores
  (incl. Stripe «cuando el cobro se active», hoy no recoge pagos),
  conservación (documentos 2.555 días, telemetría 90, solicitudes 365,
  facturación según normativa fiscal cuando exista), derechos con
  export JSON y borrado de cuenta ya implementados, reclamación AEPD.
- `/terminos`: qué es/no es GerarAI (no bróker, no custodia, no
  asesoramiento), cuenta, uso aceptable, datos de terceros y licencias,
  AGPL-3.0, disponibilidad, baja/borrado, ley española y fuero del
  consumidor, y §11 planes de pago preparados (renovación, cancelación,
  desistimiento 14 días con excepciones de contenido digital a aceptar
  expresamente antes de pagar).
- `/cookies`: solo técnicas necesarias (sesión, seguridad, idioma); sin
  publicidad ni seguimiento; consentimiento previo si algún día hay
  analítica. **Verificar inventario real de cookies antes de publicar.**
- LSSI art. 10: faltan datos del titular para venta (NIF, domicilio,
  registro si aplica) — no inventar; los aporta Nicolás al darse de alta.
- AI Act art. 50: transparencia de contenido generado por IA en Cerebro/
  expertos; revisar etiquetado antes de cobrar por Pro.
- IVA: empezar solo España; OSS si se vende a consumidores UE por encima
  del umbral de 10.000 € transfronterizos. Stripe Tax ayuda, no sustituye
  alta fiscal.

## 4. Subprocesadores y DPA (a firmar/verificar antes de cobrar)

| Proveedor | Para qué | Estado |
|---|---|---|
| Oracle Cloud (eu-madrid-1) | Hosting frontend + motor | En uso; verificar DPA/condiciones |
| MongoDB Atlas | Cuentas y datos auxiliares | En uso; verificar DPA y región |
| Cloudflare R2 | Copias de seguridad (si configurado) | Condicional; verificar |
| SMTP configurado | Avisos y restablecimiento | En uso; identificar proveedor real |
| OpenCode / Groq / Google Gemini / OpenRouter | Modelos de lenguaje (contexto de investigación/cartera) | En uso según configuración; verificar no-entrenamiento y transferencias |
| Stripe | Pagos, facturas, portal | **Preparado, no activo**; cuenta y DPA al activar |
| Fuentes de mercado (SEC EDGAR, CNMV, FMP, Finnhub, Yahoo…) | Datos por ticker, sin datos personales | Licencia comercial pendiente (ver §5) |

Mantener esta tabla sincronizada con `/privacidad` §4: si un proveedor
entra o sale, se actualizan ambas y se avisa según exija el dictamen.

## 5. Licencia de datos (bloqueante comercial, no legal-formal)

Todo lo barato es uso personal; Yahoo no tiene licencia que comprar.
Vía legal: EOD/diferido ≥15 min etiquetado con licencia de display
(pedir presupuestos escritos: Twelve Data Venture, Tiingo display…),
SEC EDGAR gratis con uso comercial. Sin licencia firmada no hay venta
pública aunque el código cobre.

## 6. Exportación, borrado y retención (ya en producto)

- Export JSON del tenant y borrado de cuenta irreversible implementados
  (ver `docs/PRIVACY_AND_DATA_RETENTION.md`); al activar cobro, el
  borrado debe cancelar también la suscripción Stripe y conservar solo
  facturación por obligación fiscal. **Pendiente de cablear al activar.**
- Backups: caducidad definida por el operador; copia externa y restore
  drill son bloqueantes v1.5 (B1–B3) antes de cobrar.

## 7. Decisiones y firmas que solo puede hacer Nicolás

1. Precio 99/199 € sí/no y fundador beta 7,99 € sí/no.
2. Alta fiscal (autónomo/SL), NIF y datos LSSI, seguro si aplica.
3. Cuenta Stripe a su nombre, productos/precios, claves en entorno.
4. Encargar dictamen legal escrito (MiFID/MAR, RGPD, consumo) y decidir
   destino de ProPicks según dictamen.
5. Presupuestos y firma de licencia de datos de display; aceptar
   EOD/diferido como producto definitivo.
6. Alcance solo-España inicial sí/no (IVA OSS si no).
7. Activar flags (`PRICING_PAGE_ENABLED`, `BILLING_ENABLED`) solo con
   1–6 cerrados y enforcement de límites cableado.

Investigación, no asesoramiento financiero ni jurídico.
