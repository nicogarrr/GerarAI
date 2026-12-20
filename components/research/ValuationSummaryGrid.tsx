'use client';

import { healthMissingLabel, readableMissingReason } from '@/lib/research/missing-reason';
import Link from 'next/link';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { isUnofficialSource } from '@/lib/research/source-quality';
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { InfoTip } from '@/components/ui/info-tip';
import { baseRateReach, baseRateText, boundedSafetyMargin, reverseBaseRateMissing, safetyMarginPercentDigits, piotroskiSignalText, valuationSummaryText, type HealthEvidence, type ValuationSummary } from '@/lib/research/valuation-summary';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { intlLocale } from '@/lib/i18n/locale';
import { metricLabel } from '@/lib/research/metric-labels';
import { ABSENCE_TOKEN } from '@/lib/absence';
import { extremeRatioSide, fairValueReading } from '@/lib/watchlist/list-overview';
import { chartPriceUnit } from '@/lib/market/chart-price-units';
import BlockDataActions from '@/components/research/BlockDataActions';
import { safeHttpUrl } from '@/lib/safe-http-url';

/** Valor justo ya resuelto por la superficie que pinta la fila (monitor de
 *  watchlist): la tarjeta lo usa tal cual en vez de re-pedir otra lectura
 *  que puede diferir en cifra, caducidad o procedencia de la fila/cabecera. */
export type SummaryFairValue = {
  value: number | null;
  publishable: boolean;
  stale?: boolean;
  currency: string | null;
  label: string;
  asOf: string | null;
  reason: string | null;
  source?: 'tesis' | 'motor' | 'motor_orientativo' | null;
  /** Valor/precio ya resuelto por la superficie de origen (watchlist). */
  ratio?: number | null;
};
export type SummaryQuote = {
  symbol: string;
  price: number | null;
  currency: string | null;
  quantity?: number;
  fairValue?: SummaryFairValue;
  /** Día de sesión del precio (YYYY-MM-DD); null/ausente = la fuente no lo fecha. */
  priceAsOf?: string | null;
};

/** Posiciones cerradas/residuales (0 acciones, p. ej. BABA) no ocupan
 *  tarjeta de valoración en Cartera: su valor justo vive en su ficha.
 *  Sin cantidad declarada (watchlist/screener) la tarjeta se queda. */
export function openQuotes(quotes: SummaryQuote[]): SummaryQuote[] {
  return quotes.filter((q) => q.quantity === undefined || q.quantity > 0);
}

/**
 * Cifra de una evidencia en la escala que lee una persona: importes compactos
 * con su divisa («391,04 mil M US$», antes «391.035.000.000 USD»), por acción
 * con dos decimales, acciones compactas. Una unidad desconocida va tal cual.
 */
export function evidenceValue(value: number, unit: string, fmt: Pick<Formatters, 'formatMoneyCompact' | 'formatMoney' | 'formatCompact' | 'formatNumber'>): string {
  const perShare = /^([A-Za-z]{3})\/share$/.exec(unit);
  if (perShare && isValidCurrencyCode(perShare[1])) return fmt.formatMoney(value, perShare[1].toUpperCase(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (isValidCurrencyCode(unit)) return fmt.formatMoneyCompact(value, unit);
  if (unit === 'shares') return fmt.formatCompact(value);
  return `${fmt.formatNumber(value, { maximumFractionDigits: 4 })}${unit && unit !== 'pure' && unit !== 'decimal' ? ` ${unit}` : ''}`;
}

function Evidence({ evidence }: { evidence: HealthEvidence[] }) {
  const t = useT();
  const locale = useLocale();
  const format = useFormat();
  const { formatMarketDate } = format;
  // La etiqueta encabeza la fila («Capital circulante: …»), así que va con
  // mayúscula inicial aunque el mapa la traiga en minúscula para su uso en
  // mitad de frase (missing-reason, provenance). Sin tocar el mapa: en el
  // texto generado de la tesis ese mismo token va en mitad de frase.
  const factLabel = (metric: string) => {
    const label = metricLabel(metric, locale);
    return label.charAt(0).toUpperCase() + label.slice(1);
  };
  // El id interno del hecho queda en el «title» (diagnóstico), no en el texto.
  // Sin etiqueta de proveedor visible (orden de Nico, 31-oct): la procedencia
  // vive en la pestaña Fuentes; #5747 la reintrodujo vía sourceDisplay y se
  // retiró de nuevo (18-nov). El aviso de calidad (no oficial) se conserva.
  // Táctil: cada evidencia enlaza a su fuente; la fila entera es el enlace a
  // min-h-8 (32 px, WCAG 2.5.8 pide 24). No se usa el pseudo-elemento
  // before:-inset-* aquí: con filas de 18-20 px de paso dos zonas de 44 px se
  // solaparían y un toque podría abrir la fuente de la fila vecina.
  return <ul className="mt-1 space-y-1 text-sm leading-relaxed text-gray-300">{evidence.map(f => <li key={f.fact_id} title={t('researchShared.valuationSummary.fact', { id: f.fact_id })}>
    {f.source_url.startsWith('https://') ? (
      <a className="-mx-1 flex min-h-11 w-full items-center rounded px-1 underline" href={safeHttpUrl(f.source_url) ?? undefined} target="_blank" rel="noopener noreferrer">
        <span>{factLabel(f.metric)}: {evidenceValue(f.value, f.unit, format)}{' · '}{formatMarketDate(f.period_end)}{isUnofficialSource(f.source_type) ? <span> · {t('research.facts.unofficial')}</span> : null}</span>
      </a>
    ) : (
      <span className="flex min-h-11 items-center">{`${factLabel(f.metric)}: ${evidenceValue(f.value, f.unit, format)}`}{' · '}{formatMarketDate(f.period_end)}{isUnofficialSource(f.source_type) ? <span> · {t('research.facts.unofficial')}</span> : null}</span>
    )}
  </li>)}</ul>;
}

const REACH_KEYS = {
  reachEq: 'researchShared.valuationSummary.reachEq',
  reachLt: 'researchShared.valuationSummary.reachLt',
  reachGt: 'researchShared.valuationSummary.reachGt',
} as const;

export function ValuationSummaryCard({ item, quote }: { item: ValuationSummary; quote: SummaryQuote }) {
  const t = useT();
  const locale = useLocale();
  const { formatMarketDate, formatNumber, formatPercent, formatPrice } = useFormat();
  // Hueco discreto, nunca «No evaluable» en grande: el porqué va tras la (i).
  const na = '—';
  const rawFair = quote.fairValue
    ? { ...item.fair_value, value: quote.fairValue.value, publishable: quote.fairValue.publishable, stale: quote.fairValue.stale === true, currency: quote.fairValue.currency, label: quote.fairValue.label, as_of: quote.fairValue.asOf, reason: quote.fairValue.reason }
    : item.fair_value;
  // Misma lectura que la fila de watchlist (fairValueReading): caducado,
  // orientativo, fuera de banda o ratio <=0,5x = sin margen. Antes la
  // tarjeta pintaba «≤ -100 %» donde la fila enseñaba el múltiplo, y un
  // margen vigente donde la fila/cabecera ya lo daban por caducado.
  const reading = fairValueReading({
    fair_value: rawFair.value,
    fair_value_publishable: rawFair.publishable,
    fair_value_source: quote.fairValue?.source ?? null,
    fair_value_label: rawFair.label,
    valuation_side: null,
    currency: rawFair.currency,
    fair_value_as_of: rawFair.as_of,
    fair_value_reason: rawFair.reason,
    fair_value_stale: rawFair.stale,
    fair_value_ratio: quote.fairValue?.ratio ?? null,
  }, quote.price, quote.currency, locale);
  // Cuarentena general: la tarjeta no pinta la cifra extrema no publicable
  // aunque la lectura de origen la trajera; el motivo de la lectura manda.
  const fair = {
    ...rawFair, value: reading.value, label: reading.label ?? '', reason: reading.reason,
    ...(reading.quarantined ? { publishable: false, warnings: undefined } : {}),
  };
  const margin = reading.margin;
  // Misma banda de cordura visible que la fila: la tarjeta enseñaba el
  // margen de un 3x sin el «Revisar» de la tabla, y un «—» pelado en un
  // 0,4x/extremo donde la fila enseña el múltiplo.
  const ratioText = reading.ratio === null ? null : formatNumber(reading.ratio, { minimumFractionDigits: reading.ratio < 1 ? 2 : 1, maximumFractionDigits: reading.ratio < 1 ? 2 : 1 });
  // Extremo: titular capado como la fila (>5× / <0,2×), nunca la cifra ni
  // el múltiplo precisos, tampoco en el title: se leían como señal fiable.
  const extremeSide = reading.sanity === 'extreme' ? extremeRatioSide(reading.ratio) : null;
  const sanityText = extremeSide ? `${extremeSide === 'above' ? '>' : '<'}${formatNumber(extremeSide === 'above' ? 5 : 0.2, { minimumFractionDigits: extremeSide === 'above' ? 0 : 1, maximumFractionDigits: extremeSide === 'above' ? 0 : 1 })}× · ${t('watchlist.page.fairValue.extreme')}`
    : reading.sanity === 'review' && ratioText ? t('watchlist.page.fairValue.review', { ratio: ratioText }) : null;
  // Motivo real de la ausencia de margen: antes todo publicable sin
  // margen se explicaba «fuera de banda», también un 0,4x dentro de
  // banda, un precio en otra divisa o sin cotización; y el caducado
  // no se explicaba nada.
  const marginMissingKey = fair.value == null || margin !== null ? null
    : fair.stale ? 'researchShared.valuationSummary.marginStale'
    : !fair.publishable ? 'researchShared.valuationSummary.marginNotPublishable'
    : reading.sanity === 'extreme' ? 'researchShared.valuationSummary.marginOutOfBand'
    : reading.sanity === 'review' ? 'researchShared.valuationSummary.marginReview'
    : 'researchShared.valuationSummary.marginNotComparable';
  // Precio en la unidad mayor del valor justo (GBp -> GBP): el margen ya
  // comparaba así, pero el veredicto exigía divisa idéntica y desaparecía
  // en Londres, o habría pintado 1.200 como libras.
  const quoteUnit = chartPriceUnit(quote.currency);
  const fairUnit = chartPriceUnit(fair.currency);
  const majorPrice = quote.price != null && Number.isFinite(quote.price) && quote.price > 0
    && quoteUnit && fairUnit && fairUnit.divisor === 1 && quoteUnit.currency === fairUnit.currency
    ? quote.price / quoteUnit.divisor : null;
  const health = item.health;
  const p = health.piotroski;
  const z = health.altman;
  const r = item.reverse_dcf;
  const baseRate = baseRateText(item.base_rate, locale);
  const reach = baseRateReach(r.base_rate_check);
  // #5381: el backend explica el N/D de la tasa base (plazo no medido, divisa sin tipo oficial…); sin esta línea la tarjeta callaba.
  const reachMissing = r.status === 'ok' ? reverseBaseRateMissing(r.base_rate_check, locale === 'en' ? 'en' : 'es') : null;
  // Sin valor justo, sin DCF inverso y sin Piotroski (ASTS/BN/RKLB/ONDS/
  // KRKNF en la auditoría): la tarjeta entera era un «No evaluable» enorme
  // con tres huecos y un desplegable. Una fila discreta con el guion de
  // ausencia y el motivo plegado dice lo mismo sin ocupar media pantalla.
  if (fair.value == null && margin === null && r.status !== 'ok' && p.score == null) {
    return <article className="surface-card min-w-0 rounded-lg border border-gray-800 bg-surface-1 px-3 py-1.5" data-testid="valuation-card-empty">
      <div className="flex min-w-0 items-center justify-between gap-2">
        <h3 className="min-w-0 text-base font-bold text-gray-100"><Link className="inline-flex min-h-11 min-w-11 items-center underline decoration-gray-700 underline-offset-4" href={`/research/${encodeURIComponent(item.ticker)}`}>{item.ticker}</Link></h3>
        <p className="shrink-0 text-right" title={fair.reason ? readableMissingReason(valuationSummaryText(fair.reason, locale), locale) : undefined}>
          <span className="block text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.fairValue')}</span>
          <span className="text-base font-bold tabular-nums text-gray-500">{ABSENCE_TOKEN}</span>
        </p>
      </div>
      {fair.reason ? <p data-testid="valuation-fair-value-reason" className="pb-2 text-sm leading-snug text-gray-400">{readableMissingReason(valuationSummaryText(fair.reason, locale), locale)}</p> : null}
    </article>;
  }
  // Tarjeta compacta (screener, cartera, watchlist): cabecera con ticker y
  // margen en una fila y métricas en dos columnas. Antes cada métrica iba
  // apilada a text-xl/2xl con p-5 y space-y-4: una tarjeta ocupaba media
  // pantalla y escanear 20 valores era interminable. Mismos datos y mismo
  // detalle desplegable; solo cambia la densidad.
  return <article className="surface-card min-w-0 rounded-lg border border-gray-800 bg-surface-1 p-3">
    <div className="flex min-w-0 items-center justify-between gap-2">
      <h3 className="min-w-0 text-base font-bold text-gray-100"><Link className="inline-flex min-h-11 min-w-11 items-center underline decoration-gray-700 underline-offset-4" href={`/research/${encodeURIComponent(item.ticker)}`}>{item.ticker}</Link></h3>
      <p className="shrink-0 text-right" data-testid="valuation-margin"><span className="block text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.margin')}</span><span className={`text-base font-bold tabular-nums ${margin === null ? 'text-gray-400' : margin > 0 ? 'text-good' : margin < 0 ? 'text-bad' : 'text-gray-100'}`}>{margin === null ? na : `${boundedSafetyMargin(margin).capped ? '≤ ' : ''}${formatPercent(boundedSafetyMargin(margin).value, { digits: safetyMarginPercentDigits(boundedSafetyMargin(margin).value) })}`}</span></p>
    </div>
    <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-2.5 text-sm">
      <div className="col-span-2"><dt className="flex items-center gap-1 text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.fairValue')}{(fair.value == null || margin === null) ? <InfoTip label={t('researchShared.valuationSummary.fairValue')}>{fair.value == null && fair.reason ? <p>{readableMissingReason(valuationSummaryText(fair.reason, locale), locale)}</p> : null}{fair.value == null ? <p>{t('researchShared.valuationSummary.inferencePending')}</p> : null}{marginMissingKey ? <p>{t(marginMissingKey)}</p> : null}</InfoTip> : null}</dt><dd className="mt-0.5">{extremeSide && fair.value != null ? <span data-testid="valuation-fair-value-capped" className="font-normal text-gray-400">{extremeSide === 'above' ? `>${formatNumber(5, { maximumFractionDigits: 0 })}×` : `<${formatNumber(0.2, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}×`}</span> : <CanonicalFairValueInline asOf={fair.as_of} currency={fair.currency} emptyLabel={na} label={fair.label} locale={locale} publishable={fair.publishable} stale={fair.stale} value={fair.value} warnings={fair.warnings} />}</dd>
        {sanityText ? <dd className="mt-1"><span data-testid="valuation-fair-value-sanity" className={`inline-block w-fit rounded border px-1.5 py-0.5 text-sm font-medium ${reading.sanity === 'extreme' ? 'border-red-400/50 text-red-300' : 'border-gray-600/60 text-gray-400'}`}>{sanityText}</span></dd> : null}
        {(reading.quarantined || (reading.kind === 'indicative' && !fair.publishable)) && reading.reason ? <dd data-testid="valuation-fair-value-reason" className="mt-1 max-w-full wrap-anywhere text-sm leading-snug text-gray-400">{reading.reason}</dd> : null}
        {baseRate ? <dd className="mt-1 text-xs leading-snug text-gray-400">{baseRate}</dd> : null}
        {/* Veredicto en llano según el VALOR INTRÍNSECO (mismo margen que la
            fila de abajo, misma divisa): la tarjeta mostraba el valor justo,
            la etiqueta de método del backend y un % sin decir si el precio
            está por encima o por debajo del valor justo, mientras el objetivo
            de analistas de la misma página apuntaba al revés (A12-vivo:
            ASTS «Muy sobrevalorado» a 71,33 US$ con objetivo 79,34 US$;
            UBER «Muy infravalorado» a 91,07 US$ con objetivo 71,00 US$).
            Sin margen (misma divisa y valor publicable) no hay veredicto. */}
        {margin !== null && fair.value != null && majorPrice !== null && fair.currency ? (
          <dd className="mt-1 text-sm font-medium leading-snug text-gray-100" data-testid="valuation-verdict">
            {margin > 0
              ? t('researchShared.valuationSummary.verdictBelow', { pct: formatPercent(margin, { digits: safetyMarginPercentDigits(margin) }), price: formatPrice(majorPrice, fair.currency), fair: formatPrice(fair.value, fair.currency) })
              : margin < -1
                ? t('researchShared.valuationSummary.verdictAboveDouble', { price: formatPrice(majorPrice, fair.currency), fair: formatPrice(fair.value, fair.currency) })
                : margin < 0
                  ? t('researchShared.valuationSummary.verdictAbove', { pct: formatPercent(-margin, { digits: safetyMarginPercentDigits(margin) }), price: formatPrice(majorPrice, fair.currency), fair: formatPrice(fair.value, fair.currency) })
                  : t('researchShared.valuationSummary.verdictAt', { price: formatPrice(majorPrice, fair.currency), fair: formatPrice(fair.value, fair.currency) })}
            {/* Sesión del precio del veredicto: las tarjetas mezclan mercados
                y el margen contra un cierre de otra sesión debe decirlo. */}
            <span className="block text-xs font-normal text-gray-400">
              {quote.priceAsOf
                ? t('researchShared.sessionDate', { date: formatMarketDate(quote.priceAsOf) })
                : t('research.dateMissing')}
            </span>
          </dd>
        ) : null}</div>
      <div className="min-w-0"><dt className="flex items-center gap-1 text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.reverseDcf')}{(r.as_of || reach || reachMissing || (r.status !== 'ok' && r.reason)) ? <InfoTip label={t('researchShared.valuationSummary.reverseDcf')}>{r.as_of ? <p>{t('researchShared.valuationSummary.scenarioNote')}</p> : null}{r.status === 'ok' && reach ? <><p data-testid="reverse-dcf-base-rate-reach">{t(REACH_KEYS[reach.key], { pct: formatPercent(reach.share, { digits: 0 }), years: r.base_rate_check?.horizon_years ?? '' })}</p>{r.base_rate_check?.formula ? <p>{r.base_rate_check.formula}</p> : null}</> : null}{r.status !== 'ok' && r.reason ? <p>{readableMissingReason(valuationSummaryText(r.reason, locale), locale)}</p> : null}{reachMissing ? <p data-testid="reverse-dcf-base-rate-missing">{t('researchShared.valuationSummary.reachNone', { reason: reachMissing })}</p> : null}</InfoTip> : null}</dt><dd className="text-base font-semibold text-gray-100 tabular-nums">{r.status === 'ok' && r.required_revenue_growth != null ? t('researchShared.valuationSummary.perYear', { pct: formatPercent(r.required_revenue_growth) }) : na}</dd>
        {r.as_of ? <dd className="mt-0.5 text-xs leading-snug text-gray-400 tabular-nums">{valuationSummaryText(r.source, locale)} · {formatMarketDate(r.as_of)}{r.market_price != null && fair.currency && isValidCurrencyCode(fair.currency) ? t('researchShared.valuationSummary.modelPrice', { price: formatPrice(r.market_price, fair.currency) }) : ''}.</dd> : null}
</div>
      <div className="min-w-0"><dt className="text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.piotroski')}</dt><dd className="text-base font-semibold text-gray-100 tabular-nums">{p.score == null ? t('researchShared.valuationSummary.piotroskiPartial', { count: p.evaluated }) : p.partial ? t('researchShared.valuationSummary.piotroskiPartialScore', { score: p.score, count: p.evaluated }) : `${p.score}/9`}</dd>
        <dd className="mt-0.5 text-xs leading-snug text-gray-400">{health.period_end ? t('researchShared.valuationSummary.fiscalYear', { date: formatMarketDate(health.period_end) }) : readableMissingReason(valuationSummaryText(health.reason ?? '', locale), locale)}</dd>
        {/* Qué significa la nota, en llano y a la vista (antes solo el
            número y, al desplegar, fórmulas con notación (t)/(t-1)). */}
        <dd className="mt-0.5 text-xs leading-snug text-gray-400">{t('researchShared.valuationSummary.piotroskiExplain')}</dd>
        {health.context === 'early_revenue' ? <dd className="mt-0.5 text-xs leading-snug text-gray-400" data-testid="health-early-revenue-context">{t('researchShared.valuationSummary.earlyRevenueContext')}</dd> : null}</div>
    </dl>
    <details className="mt-2 border-t border-gray-800/70 text-sm leading-relaxed text-gray-300"><summary className="flex min-h-11 cursor-pointer items-center py-1 text-sm font-medium text-teal-300">{t('researchShared.valuationSummary.details')}</summary>
      {health.reason ? <p className="my-2">{readableMissingReason(valuationSummaryText(health.reason, locale), locale)}</p> : null}
      <ul className="space-y-3">{p.signals.map(signal => <li key={signal.id} className="border-t border-gray-800 pt-2"><p className="text-gray-200">{piotroskiSignalText(signal, locale).label}: {signal.point === 1 ? t('researchShared.valuationSummary.piotroskiPoint') : signal.point === 0 ? t('researchShared.valuationSummary.piotroskiNoPoint') : t('researchShared.valuationSummary.piotroskiNoData')}</p><p className="mt-1 break-words">{piotroskiSignalText(signal, locale).formula}</p>{signal.missing_input ? <p>{t('researchShared.valuationSummary.pending', { item: healthMissingLabel(signal.missing_input, locale) })}</p> : null}<Evidence evidence={signal.evidence} /></li>)}</ul>
      <p className="mt-3">Altman Z&apos;&apos;: {z.score == null ? na : z.score.toLocaleString(intlLocale(locale), { maximumFractionDigits: 2 })}{z.score != null ? ` · ${t(z.score > 2.6 ? 'researchShared.valuationSummary.altmanZoneSafe' : z.score >= 1.1 ? 'researchShared.valuationSummary.altmanZoneGrey' : 'researchShared.valuationSummary.altmanZoneDistress')}` : ''}. {t('researchShared.valuationSummary.altmanNote')}</p>
      {/* Sin este contexto, un Z bajo en una empresa aún sin ingresos
          (ASTS) se lee como quiebra inminente y no como foto contable. */}
      {health.context === 'early_revenue' || z.context === 'early_revenue' ? <p className="mt-1" data-testid="altman-early-revenue-context">{t('researchShared.valuationSummary.earlyRevenueContext')}</p> : null}
      {/* Qué es Altman Z'': se abre con un toque (en iPhone no hay «pasar el ratón»), como la «Fórmula» del consenso. */}
      <details className="mt-1" data-testid="altman-explain"><summary className="inline-flex min-h-[44px] cursor-pointer items-center text-teal-300 sm:min-h-0">{t('researchShared.valuationSummary.altmanExplainSummary')}</summary>
        <p className="mt-1 break-words">{t('researchShared.valuationSummary.altmanExplain')}</p>
        <p className="mt-1 break-words">{t('researchShared.valuationSummary.altmanFormula')}</p>
      </details>
      {z.reason ? <p>{t('researchShared.valuationSummary.pending', { item: healthMissingLabel(z.reason, locale) })}</p> : null}<Evidence evidence={z.evidence ?? []} />
      <p className="mt-2">{valuationSummaryText(health.notice, locale)} {t('researchShared.valuationSummary.profitNote')}</p>
      <p className="mt-2 flex flex-wrap gap-x-4"><a className="inline-flex min-h-[44px] items-center underline" target="_blank" rel="noopener noreferrer" href={safeHttpUrl(p.methodology_url) ?? undefined}>{t('researchShared.valuationSummary.piotroskiMethod')}</a><a className="inline-flex min-h-[44px] items-center underline" target="_blank" rel="noopener noreferrer" href={safeHttpUrl(z.methodology_url) ?? undefined}>{t('researchShared.valuationSummary.altmanMethod')}</a></p>
    </details>
    <div className="mt-2 border-t border-gray-800/70 pt-2">
      <BlockDataActions
        filename={`gerarai-valoracion-${item.ticker.toLowerCase()}`}
        block={{
          title: `${t('researchShared.valuationSummary.fairValue')} · ${item.ticker}`,
          headers: [t('researchShared.blockActions.metric'), t('researchShared.blockActions.value')],
          rows: [
            ['ticker', item.ticker],
            [t('researchShared.valuationSummary.fairValue'), extremeSide ? null : fair.value],
            ['currency', fair.currency],
            [t('researchShared.valuationSummary.margin'), margin],
            [t('researchShared.valuationSummary.reverseDcf'), r.status === 'ok' ? r.required_revenue_growth : null],
            [t('researchShared.valuationSummary.piotroski'), p.score],
            ['Altman Z', z.score],
          ],
          source: `GerarAI · ${fair.label}`,
          asOf: fair.as_of,
          apiPath: `/api/v1/companies/${encodeURIComponent(item.ticker)}/valuation`,
        }}
      />
    </div>
  </article>;
}

/** Tarjetas en el orden de la lista de arriba (watchlist/cartera), no en el del backend. */
export function orderedSummaries(items: Record<string, ValuationSummary>, quotes: SummaryQuote[]): ValuationSummary[] {
  const rank = new Map<string, number>();
  quotes.forEach((q, i) => { const k = q.symbol.toUpperCase(); if (!rank.has(k)) rank.set(k, i); });
  return Object.values(items).sort((a, b) => (rank.get(a.ticker.toUpperCase()) ?? Infinity) - (rank.get(b.ticker.toUpperCase()) ?? Infinity));
}

/** Same compact reading in portfolio, watchlist and discovery. One batch, no new model. */
/** Sin respuesta en este tiempo el lote se da por fallido y se ofrece reintentar. */
export const VALUATION_SUMMARY_TIMEOUT_MS = 15_000;
/** Símbolos por lote: el screener pide 25 y watchlist hasta 60; en un solo
 *  lote la sección no pintaba nada hasta que el backend terminaba con todos
 *  (y al pasar el presupuesto, reintentar repetía el lote entero). Por lotes
 *  las primeras tarjetas salen en cuanto llega su lote y un fallo solo
 *  afecta a sus símbolos. */
export const VALUATION_SUMMARY_BATCH_SIZE = 6;
const VALUATION_SUMMARY_CONCURRENCY = 2;
/** Resúmenes de instantáneas persistidas (salud anual, valor justo guardado):
 *  5 min de caché por símbolo en el cliente; volver al screener o saltar de
 *  sector y regresar no vuelve a pedir lo ya leído. El margen se recalcula
 *  con la cotización fresca de la página, no con la de la caché. */
const VALUATION_SUMMARY_CACHE_TTL_MS = 5 * 60_000;
const summaryCache = new Map<string, { at: number; item: ValuationSummary | null }>();

export function clearValuationSummaryCache() {
  summaryCache.clear();
}

function cachedSummaries(symbols: string[]): { items: Record<string, ValuationSummary>; missing: string[] } {
  const now = Date.now();
  const items: Record<string, ValuationSummary> = {};
  const missing: string[] = [];
  for (const symbol of symbols) {
    const hit = summaryCache.get(symbol);
    if (hit && now - hit.at < VALUATION_SUMMARY_CACHE_TTL_MS) {
      if (hit.item) items[symbol] = hit.item;
    } else {
      missing.push(symbol);
    }
  }
  return { items, missing };
}

type GridState = {
  key: string;
  attempt: number;
  items: Record<string, ValuationSummary>;
  failed: string[];
  pending: number;
};

export default function ValuationSummaryGrid({ quotes: allQuotes }: { quotes: SummaryQuote[] }) {
  const t = useT();
  const quotes = openQuotes(allQuotes);
  // Sin corte a 60: truncar dejaba tarjetas fuera sin declararlo mientras
  // las filas sí estaban. Los lotes de 6 con concurrencia 2 ya acotan.
  const symbols = [...new Set(quotes.map(q => q.symbol.toUpperCase()))].sort();
  const key = symbols.join(',');
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<GridState | null>(null);
  // La caché se lee en el render: volver a la sección pinta al instante lo
  // ya leído y el efecto solo pide los símbolos que faltan (al reintentar,
  // solo los del lote fallido).
  const cached = cachedSummaries(symbols);
  useEffect(() => {
    if (!key) return;
    let active = true;
    const { missing } = cachedSummaries(key.split(','));
    const batches: string[][] = [];
    for (let i = 0; i < missing.length; i += VALUATION_SUMMARY_BATCH_SIZE) {
      batches.push(missing.slice(i, i + VALUATION_SUMMARY_BATCH_SIZE));
    }
    if (!batches.length) return () => { active = false; };
    let pending = batches.length;
    const settle = (update: (prev: GridState) => GridState) => {
      if (!active) return;
      pending -= 1;
      setState(prev => {
        const base = prev && prev.key === key && prev.attempt === attempt
          ? prev
          : { key, attempt, items: {}, failed: [], pending: batches.length };
        return { ...update(base), pending };
      });
    };
    let next = 0;
    const runBatch = async (batch: string[]) => {
      try {
        // Ruta GET propia: las server actions de un cliente van EN SERIE (medido
        // en prod 8-dic-2026) y esta lectura convive con extended-quotes y
        // analyst-targets; con fetch corre en paralelo a ellas.
        // Abortar de verdad al vencer el plazo: sin esto la petición
        // colgada seguía viva y Reintentar apilaba otra encima. Temporizador
        // propio además de la señal: el plazo se declara aunque el fetch
        // nunca responda ni rechace.
        const controller = new AbortController();
        let timer: ReturnType<typeof setTimeout> | undefined;
        const deadline = new Promise<never>((_, reject) => {
          timer = setTimeout(() => { controller.abort(); reject(new Error('valuation summaries timeout')); }, VALUATION_SUMMARY_TIMEOUT_MS);
        });
        // El plazo cubre también el cuerpo: antes el temporizador se
        // limpiaba al llegar las cabeceras y un json que nunca terminaba
        // dejaba el lote en «Cargando…» para siempre (pending sin resolver).
        const body = await Promise.race([
          (async () => {
            const response = await fetch(`/api/valuation-summaries?symbols=${encodeURIComponent(batch.join(','))}`, {
              cache: 'no-store',
              signal: controller.signal,
            });
            return response.ok
              ? await response.json() as { data?: Record<string, ValuationSummary> | null; error?: string | null }
              : null;
          })(),
          deadline,
        ]).finally(() => clearTimeout(timer));
        // sectionResponse degrada a 200 {data:{}, error:clave} cuando el motor
        // falla: eso es un fallo (Reintentar), nunca una lista vacía.
        if (!body || body.error || !body.data) throw new Error('valuation summaries unavailable');
        const data = body.data;
        const at = Date.now();
        for (const symbol of batch) summaryCache.set(symbol, { at, item: data[symbol] ?? null });
        settle(prev => ({ ...prev, items: { ...prev.items, ...data } }));
      } catch {
        settle(prev => ({ ...prev, failed: [...prev.failed, ...batch] }));
      }
    };
    const worker = async () => {
      while (active && next < batches.length) {
        const batch = batches[next++];
        await runBatch(batch);
      }
    };
    void Promise.all(Array.from({ length: Math.min(VALUATION_SUMMARY_CONCURRENCY, batches.length) }, worker));
    return () => { active = false; };
  }, [key, attempt]);
  if (!key) return null;
  const current = state?.key === key && state.attempt === attempt ? state : null;
  const cards = orderedSummaries({ ...cached.items, ...current?.items }, quotes);
  const loading = current ? current.pending > 0 : cached.missing.length > 0;
  const failed = current?.failed ?? [];
  return <section aria-label={t('researchShared.valuationSummary.title')} className="min-w-0 space-y-2">
    <h2 className="flex items-center gap-1 text-lg font-bold text-gray-100">{t('researchShared.valuationSummary.title')}<InfoTip label={t('researchShared.valuationSummary.title')}><p>{t('researchShared.valuationSummary.marginHelp')}</p><p>{t('researchShared.valuationSummary.reconcileNote')}</p></InfoTip></h2>
    {/* Reconciliación (auditoría 8 §3): en la misma tarjeta conviven valor
        justo, margen de seguridad y DCF inverso con su «precio del modelo».
        Ese precio NO es una valoración: es el precio de mercado que usó el
        DCF inverso (backend: reverse_dcf.market_price = current_price del
        snapshot), por eso se reetiqueta. El margen y el DCF inverso
        responden preguntas distintas y no se contradicen. */}
    {cards.length > 0 ? <div className="grid min-w-0 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">{cards.map(item => <ValuationSummaryCard key={item.ticker} item={item} quote={quotes.find(q => q.symbol.toUpperCase() === item.ticker) ?? { symbol: item.ticker, price: null, currency: null }} />)}</div> : null}
    {loading ? <p role="status" aria-busy="true" className="flex items-center gap-2 text-sm text-gray-400"><Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-teal-400" />{t('researchShared.valuationSummary.loading')}</p> : null}
    {!loading && failed.length > 0 ? <div className="flex flex-wrap items-center gap-3"><p className="text-sm text-gray-400">{t('researchShared.valuationSummary.failed')}</p><button className="inline-flex min-h-11 items-center rounded-md border border-gray-700 px-4 text-sm font-medium text-teal-300 hover:border-teal-700 hover:text-teal-200" onClick={() => setAttempt(n => n + 1)} type="button">{t('researchShared.valuationSummary.retry')}</button></div> : null}
    {!loading && failed.length === 0 && cards.length === 0 ? <p className="text-sm text-gray-400">{t('researchShared.valuationSummary.empty')}</p> : null}
  </section>;
}
