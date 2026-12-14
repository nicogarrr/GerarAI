'use client';

import Link from 'next/link';
import { CanonicalFairValueInline } from '@/components/research/CanonicalFairValueInline';
import { isUnofficialSource } from '@/lib/research/source-quality';
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { InfoTip } from '@/components/ui/info-tip';
import { baseRateReach, baseRateText, boundedSafetyMargin, reverseBaseRateMissing, healthMissingLabel, piotroskiSignalText, safetyMargin, valuationSummaryText, type HealthEvidence, type ValuationSummary } from '@/lib/research/valuation-summary';
import { isValidCurrencyCode, type Formatters } from '@/lib/format';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { intlLocale } from '@/lib/i18n/locale';
import { metricLabel } from '@/lib/research/metric-labels';
import { readableMissingReason } from '@/lib/research/missing-reason';
import { ABSENCE_TOKEN } from '@/lib/absence';

export type SummaryQuote = { symbol: string; price: number | null; currency: string | null; quantity?: number };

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
      <a className="-mx-1 flex min-h-11 w-full items-center rounded px-1 underline" href={f.source_url} target="_blank" rel="noopener noreferrer">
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
  const { formatMarketDate, formatPercent, formatPrice } = useFormat();
  // Hueco discreto, nunca «No evaluable» en grande: el porqué va tras la (i).
  const na = '—';
  const fair = item.fair_value;
  const margin = safetyMargin(quote.price, quote.currency, fair);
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
      {fair.reason ? <details className="text-sm text-gray-400"><summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300">{t('researchShared.valuationSummary.details')}</summary><p className="pb-2 leading-snug">{readableMissingReason(valuationSummaryText(fair.reason, locale), locale)}</p></details> : null}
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
      <p className="shrink-0 text-right" data-testid="valuation-margin"><span className="block text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.margin')}</span><span className={`text-base font-bold tabular-nums ${margin === null ? 'text-gray-400' : margin > 0 ? 'text-good' : margin < 0 ? 'text-bad' : 'text-gray-100'}`}>{margin === null ? na : `${boundedSafetyMargin(margin).capped ? '≤ ' : ''}${formatPercent(boundedSafetyMargin(margin).value)}`}</span></p>
    </div>
    <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-2.5 text-sm">
      <div className="col-span-2"><dt className="flex items-center gap-1 text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.fairValue')}{(fair.value == null || margin === null) ? <InfoTip label={t('researchShared.valuationSummary.fairValue')}>{fair.value == null && fair.reason ? <p>{readableMissingReason(valuationSummaryText(fair.reason, locale), locale)}</p> : null}{fair.value == null ? <p>{t('researchShared.valuationSummary.inferencePending')}</p> : null}{fair.value != null && margin === null ? <p>{t('researchShared.valuationSummary.marginOutOfBand')}</p> : null}</InfoTip> : null}</dt><dd className="mt-0.5"><CanonicalFairValueInline asOf={fair.as_of} currency={fair.currency} emptyLabel={na} label={fair.label} locale={locale} publishable={fair.publishable} stale={fair.stale} value={fair.value} warnings={fair.warnings} /></dd>
        {baseRate ? <dd className="mt-1 text-xs leading-snug text-gray-400">{baseRate}</dd> : null}
        {/* Veredicto en llano según el VALOR INTRÍNSECO (mismo margen que la
            fila de abajo, misma divisa): la tarjeta mostraba el valor justo,
            la etiqueta de método del backend y un % sin decir si el precio
            está por encima o por debajo del valor justo, mientras el objetivo
            de analistas de la misma página apuntaba al revés (A12-vivo:
            ASTS «Muy sobrevalorado» a 71,33 US$ con objetivo 79,34 US$;
            UBER «Muy infravalorado» a 91,07 US$ con objetivo 71,00 US$).
            Sin margen (misma divisa y valor publicable) no hay veredicto. */}
        {margin !== null && fair.value != null && quote.price != null && fair.currency && quote.currency === fair.currency ? (
          <dd className="mt-1 text-sm font-medium leading-snug text-gray-100" data-testid="valuation-verdict">
            {margin > 0
              ? t('researchShared.valuationSummary.verdictBelow', { pct: formatPercent(margin), price: formatPrice(quote.price, fair.currency), fair: formatPrice(fair.value, fair.currency) })
              : margin < -1
                ? t('researchShared.valuationSummary.verdictAboveDouble', { price: formatPrice(quote.price, fair.currency), fair: formatPrice(fair.value, fair.currency) })
                : margin < 0
                  ? t('researchShared.valuationSummary.verdictAbove', { pct: formatPercent(-margin), price: formatPrice(quote.price, fair.currency), fair: formatPrice(fair.value, fair.currency) })
                  : t('researchShared.valuationSummary.verdictAt', { price: formatPrice(quote.price, fair.currency), fair: formatPrice(fair.value, fair.currency) })}
          </dd>
        ) : null}</div>
      <div className="min-w-0"><dt className="flex items-center gap-1 text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.reverseDcf')}{(r.as_of || reach || reachMissing || (r.status !== 'ok' && r.reason)) ? <InfoTip label={t('researchShared.valuationSummary.reverseDcf')}>{r.as_of ? <p>{t('researchShared.valuationSummary.scenarioNote')}</p> : null}{r.status === 'ok' && reach ? <><p data-testid="reverse-dcf-base-rate-reach">{t(REACH_KEYS[reach.key], { pct: formatPercent(reach.share, { digits: 0 }), years: r.base_rate_check?.horizon_years ?? '' })}</p>{r.base_rate_check?.formula ? <p>{r.base_rate_check.formula}</p> : null}</> : null}{r.status !== 'ok' && r.reason ? <p>{readableMissingReason(valuationSummaryText(r.reason, locale), locale)}</p> : null}{reachMissing ? <p data-testid="reverse-dcf-base-rate-missing">{t('researchShared.valuationSummary.reachNone', { reason: reachMissing })}</p> : null}</InfoTip> : null}</dt><dd className="text-base font-semibold text-gray-100 tabular-nums">{r.status === 'ok' && r.required_revenue_growth != null ? t('researchShared.valuationSummary.perYear', { pct: formatPercent(r.required_revenue_growth) }) : na}</dd>
        {r.as_of ? <dd className="mt-0.5 text-xs leading-snug text-gray-400 tabular-nums">{valuationSummaryText(r.source, locale)} · {formatMarketDate(r.as_of)}{r.market_price != null && fair.currency && isValidCurrencyCode(fair.currency) ? t('researchShared.valuationSummary.modelPrice', { price: formatPrice(r.market_price, fair.currency) }) : ''}.</dd> : null}
</div>
      <div className="min-w-0"><dt className="text-xs font-medium text-gray-400">{t('researchShared.valuationSummary.piotroski')}</dt><dd className="text-base font-semibold text-gray-100 tabular-nums">{p.score == null ? t('researchShared.valuationSummary.piotroskiPartial', { count: p.evaluated }) : p.partial ? t('researchShared.valuationSummary.piotroskiPartialScore', { score: p.score, count: p.evaluated }) : `${p.score}/9`}</dd>
        <dd className="mt-0.5 text-xs leading-snug text-gray-400">{health.period_end ? t('researchShared.valuationSummary.fiscalYear', { date: formatMarketDate(health.period_end) }) : readableMissingReason(valuationSummaryText(health.reason ?? '', locale), locale)}</dd></div>
    </dl>
    <details className="mt-2 border-t border-gray-800/70 text-sm leading-relaxed text-gray-300"><summary className="flex min-h-11 cursor-pointer items-center py-1 text-sm font-medium text-teal-300">{t('researchShared.valuationSummary.details')}</summary>
      {health.reason ? <p className="my-2">{readableMissingReason(valuationSummaryText(health.reason, locale), locale)}</p> : null}
      <ul className="space-y-3">{p.signals.map(signal => <li key={signal.id} className="border-t border-gray-800 pt-2"><p className="text-gray-200">{piotroskiSignalText(signal, locale).label}: {signal.point ?? na}</p><p className="mt-1 break-words">{piotroskiSignalText(signal, locale).formula}</p>{signal.missing_input ? <p>{t('researchShared.valuationSummary.pending', { item: healthMissingLabel(signal.missing_input, locale) })}</p> : null}<Evidence evidence={signal.evidence} /></li>)}</ul>
      <p className="mt-3">Altman Z&apos;&apos;: {z.score == null ? na : z.score.toLocaleString(intlLocale(locale), { maximumFractionDigits: 2 })}. {t('researchShared.valuationSummary.altmanNote')}</p>
      {/* Qué es Altman Z'': se abre con un toque (en iPhone no hay «pasar el ratón»), como la «Fórmula» del consenso. */}
      <details className="mt-1" data-testid="altman-explain"><summary className="inline-flex min-h-[44px] cursor-pointer items-center text-teal-300 sm:min-h-0">{t('researchShared.valuationSummary.altmanExplainSummary')}</summary>
        <p className="mt-1 break-words">{t('researchShared.valuationSummary.altmanExplain')}</p>
        <p className="mt-1 break-words">{t('researchShared.valuationSummary.altmanFormula')}</p>
      </details>
      {z.reason ? <p>{t('researchShared.valuationSummary.pending', { item: healthMissingLabel(z.reason, locale) })}</p> : null}<Evidence evidence={z.evidence ?? []} />
      <p className="mt-2">{valuationSummaryText(health.notice, locale)} {t('researchShared.valuationSummary.profitNote')}</p>
      <p className="mt-2 flex flex-wrap gap-x-4"><a className="inline-flex min-h-[44px] items-center underline" target="_blank" rel="noopener noreferrer" href={p.methodology_url}>{t('researchShared.valuationSummary.piotroskiMethod')}</a><a className="inline-flex min-h-[44px] items-center underline" target="_blank" rel="noopener noreferrer" href={z.methodology_url}>{t('researchShared.valuationSummary.altmanMethod')}</a></p>
    </details>
  </article>;
}

/** Tarjetas en el orden de la lista de arriba (watchlist/cartera), no en el del backend. */
export function orderedSummaries(items: Record<string, ValuationSummary>, quotes: SummaryQuote[]): ValuationSummary[] {
  const rank = new Map<string, number>();
  quotes.forEach((q, i) => { const k = q.symbol.toUpperCase(); if (!rank.has(k)) rank.set(k, i); });
  return Object.values(items).sort((a, b) => (rank.get(a.ticker.toUpperCase()) ?? Infinity) - (rank.get(b.ticker.toUpperCase()) ?? Infinity));
}

/** Same compact reading in portfolio, watchlist and discovery. One batch, no new model. */
/** Sin respuesta en este tiempo la carga se da por fallida y se ofrece reintentar. */
export const VALUATION_SUMMARY_TIMEOUT_MS = 30_000;

export default function ValuationSummaryGrid({ quotes: allQuotes }: { quotes: SummaryQuote[] }) {
  const t = useT();
  const quotes = openQuotes(allQuotes);
  const key = [...new Set(quotes.map(q => q.symbol.toUpperCase()))].sort().slice(0, 60).join(',');
  const [loaded, setLoaded] = useState<{ key: string; attempt: number; items: Record<string, ValuationSummary>; failed: boolean } | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!key) return;
    let active = true;
    const timer = setTimeout(() => { if (active) setLoaded({ key, attempt, items: {}, failed: true }); }, VALUATION_SUMMARY_TIMEOUT_MS);
    // Ruta GET propia: las server actions de un cliente van EN SERIE (medido
    // en prod 8-dic-2026) y esta lectura convive con extended-quotes y
    // analyst-targets; con fetch corre en paralelo a ellas.
    fetch(`/api/valuation-summaries?symbols=${encodeURIComponent(key)}`, {
      cache: 'no-store',
      // A16 rendimiento: el timer de UI declaraba fallo a los 30 s pero
      // la peticion seguia viva; pulsar Reintentar apilaba otra encima
      // de la colgada (amplificador A11 en pequeno). Abortar de verdad.
      signal: AbortSignal.timeout(VALUATION_SUMMARY_TIMEOUT_MS),
    })
      .then(response => (response.ok ? response.json() as Promise<{ data?: Record<string, ValuationSummary> | null; error?: string | null }> : Promise.reject(new Error('valuation summaries unavailable'))))
      .then(body => {
        // sectionResponse degrada a 200 {data:{}, error:clave} cuando el motor
        // falla: eso es un fallo (Reintentar), nunca una lista vacía.
        if (body.error || !body.data) throw new Error('valuation summaries unavailable');
        if (active) { clearTimeout(timer); setLoaded({ key, attempt, items: body.data, failed: false }); }
      })
      .catch(() => { if (active) { clearTimeout(timer); setLoaded({ key, attempt, items: {}, failed: true }); } });
    return () => { active = false; clearTimeout(timer); };
  }, [key, attempt]);
  if (!key) return null;
  const current = loaded?.key === key && loaded.attempt === attempt ? loaded : null;
  return <section aria-label={t('researchShared.valuationSummary.title')} className="min-w-0 space-y-2">
    <h2 className="flex items-center gap-1 text-lg font-bold text-gray-100">{t('researchShared.valuationSummary.title')}<InfoTip label={t('researchShared.valuationSummary.title')}><p>{t('researchShared.valuationSummary.marginHelp')}</p><p>{t('researchShared.valuationSummary.reconcileNote')}</p></InfoTip></h2>
    {/* Reconciliación (auditoría 8 §3): en la misma tarjeta conviven valor
        justo, margen de seguridad y DCF inverso con su «precio del modelo».
        Ese precio NO es una valoración: es el precio de mercado que usó el
        DCF inverso (backend: reverse_dcf.market_price = current_price del
        snapshot), por eso se reetiqueta. El margen y el DCF inverso
        responden preguntas distintas y no se contradicen. */}
    {!current ? <p role="status" aria-busy="true" className="flex items-center gap-2 text-sm text-gray-400"><Loader2 aria-hidden="true" className="h-4 w-4 animate-spin text-teal-400" />{t('researchShared.valuationSummary.loading')}</p> : current.failed ? <div className="flex flex-wrap items-center gap-3"><p className="text-sm text-gray-400">{t('researchShared.valuationSummary.failed')}</p><button className="inline-flex min-h-11 items-center rounded-md border border-gray-700 px-4 text-sm font-medium text-teal-300 hover:border-teal-700 hover:text-teal-200" onClick={() => setAttempt(n => n + 1)} type="button">{t('researchShared.valuationSummary.retry')}</button></div> : <div className="grid min-w-0 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">{orderedSummaries(current.items, quotes).map(item => <ValuationSummaryCard key={item.ticker} item={item} quote={quotes.find(q => q.symbol.toUpperCase() === item.ticker) ?? { symbol: item.ticker, price: null, currency: null }} />)}{Object.keys(current.items).length === 0 ? <p className="text-sm text-gray-400">{t('researchShared.valuationSummary.empty')}</p> : null}</div>}
  </section>;
}
