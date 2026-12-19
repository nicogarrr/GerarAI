import Link from 'next/link';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import type { ReactNode } from 'react';
import { chartPriceUnit } from '@/lib/market/chart-price-units';

import DcaWatchCard from '@/components/watchlist/DcaWatchCard';
import { SotpBreakdownView } from '@/components/research/SotpBreakdownSection';
import { AnalystReportNav, publishedNav } from '@/components/research/AnalystReportNav';
import { baseRateReach } from '@/lib/research/valuation-summary';
import { consensusRows, consensusSourceUrl, fairValueRange, thesisRisks, userEstimates, reportVsPrice, type ConsensusRow, type OwnConsensusCell, type ReportCell, type ReportInputs, type ReportPeriod } from '@/lib/research/analyst-report';
import { upcomingCatalysts, thesisCatalystLabel } from '@/lib/research/catalyst-label';
import { cleanThesisText } from '@/lib/research/thesis-text';
import { readingSections } from '@/lib/research/thesis-reading-sections';
import { readableInk } from '@/lib/dca/readable-ink';
import { dcaEngineText } from '@/lib/dca/engine-text';
import { readableMissingReason } from '@/lib/research/missing-reason';
import { valuationSummaryText } from '@/lib/research/valuation-summary';
import { shortsText } from '@/lib/research/shorts-text';
import type { Formatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

type T = TranslateFn;

const BOX = 'min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 break-inside-avoid';
const H2 = 'mb-3 border-b border-gray-800 pb-1 text-sm font-semibold uppercase tracking-wide text-teal-300';

/**
 * «Informe» de una empresa con formato de nota de analista: cabecera (nivel
 * DCA y rango de valor justo, nunca una recomendación), datos de mercado,
 * cifras reales y estimaciones del usuario (marcadas como suyas), resumen y
 * puntos clave de su tesis publicada, desglose por partes con sus escenarios,
 * las líneas de honestidad del valor justo, riesgos y la tesis completa.
 * Puro: todo llega ya leído (ver app/(root)/research/[ticker]/informe).
 */
export function AnalystReportView({ data, t, fmt, locale }: { data: ReportInputs; t: T; fmt: Formatters; locale: Locale }) {
  const { report, card, fair, thesis, sotp, honesty, keyStats, shorts } = data;
  const ticker = data.ticker;
  const market = report?.market;
  const na = t('research.informe.na');
  const money = (v: number | null | undefined, unit: string | null | undefined, digits = 2) => {
    const u = chartPriceUnit(unit);
    return v == null || !u ? na : fmt.formatMoney(v / u.divisor, u.currency, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  };
  const big = (v: number | null | undefined, unit?: string | null) => {
    const u = chartPriceUnit(unit);
    return v == null || !u ? na : fmt.formatMoneyCompact(v / u.divisor, u.currency);
  };
  const count = (v: number | null | undefined) => (v == null ? na : fmt.formatCompact(v));
  const pct = (v: number | null) => (v == null ? na : fmt.formatPercent(v, { fromRatio: true, digits: 1, signDisplay: 'always' }));
  const price = market?.price ?? card?.current?.close ?? sotp?.price ?? null;
  const priceCurrency = market?.price != null ? market.currency : card?.current?.close != null ? null : sotp?.price_currency;
  const fairCurrency = fair?.currency;
  const priceDate = market?.price_date ?? card?.current?.signal_date ?? sotp?.price_as_of ?? null;
  // La cabecera muestra un CIERRE (el del informe) y la tarjeta DCA puede usar el precio actual:
  // el rótulo dice cuál es para que dos precios distintos en la página no parezcan una contradicción.
  const priceIsClose = market?.price != null ? Boolean(market.price_date) : card?.current?.close != null && card.current.close_kind !== 'live';
  const priceLabel = priceIsClose && priceDate
    ? t('research.informe.priceClose', { date: fmt.formatMarketDate(priceDate, { day: 'numeric', month: 'short' }) })
    : t('research.informe.price');
  // Usa la decisión booleana del resumen canónico, no el estado de una
  // tesis o de un motor. Sin permiso explícito, no muestra valor, rango
  // ni comparación con el precio en la cabecera.
  const publishableFair = fair?.publishable === true ? fair : null;
  const range = publishableFair ? fairValueRange(publishableFair, thesis, data.engineRange) : null;
  const rangeCurrency = range?.source === 'engine' ? data.engineRange?.currency : fairCurrency;
  const zone = card?.available ? card.current : undefined;
  const sections = thesis ? readingSections(thesis) : [];
  const risks = thesisRisks(thesis, sections);
  // Solo el desglose PROPIO (origin 'saved') se presenta como «tus
  // estimaciones»: el ejemplo horneado y la propuesta de los agentes no son
  // del visitante y ya se muestran en Valoración con su etiqueta correcta.
  const ownEstimates = sotp?.origin === 'saved' ? userEstimates(sotp) : null;
  const enc = encodeURIComponent(ticker);
  const r52 = keyStats?.range_52w ?? null;
  const shortRatio = shorts?.data?.short_volume_ratio ?? null;
  // La tasa base ya va dentro del desglose por partes cuando lo hay: no se repite.
  const honestyLines = [honesty.trackRecord, sotp ? null : honesty.baseRate, honesty.sbc, honesty.impliedGrowth].filter((x): x is string => Boolean(x));

  return (
    <article className="print-document mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-4" data-testid="analyst-report">
      <header className="rounded-xl border border-gray-800 bg-surface-1 p-4 break-inside-avoid">
        <p className="text-xs uppercase tracking-wide text-gray-400">{t('research.informe.kicker', { date: fmt.formatMarketDate(data.today) })}</p>
        <h1 className="mt-1 text-2xl font-semibold text-gray-100">{report?.company ?? ticker} <span className="text-gray-400">({ticker})</span></h1>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <p className="text-xs text-gray-500">{t('research.informe.dcaLevel')}</p>
            {zone ? (
              <p className="mt-1"><span className="inline-block rounded px-2 py-0.5 text-sm font-semibold" data-testid="informe-dca" style={{ backgroundColor: zone.color, color: readableInk(zone.color, zone.fg) }}>{dcaEngineText(zone.label, t)}</span>
                <span className="block text-xs text-gray-400">{dcaEngineText(zone.zone, t)}{zone.months_in_zone !== null ? ` · ${t('research.informe.monthsInZone', { n: zone.months_in_zone })}` : null}</span></p>
            ) : <p className="mt-1 text-gray-300">{na}</p>}
          </div>
          <div>
            <p className="text-xs text-gray-500">{t('research.informe.fairValue')}</p>
            <p className="mt-1 text-lg font-semibold text-gray-100" data-testid="informe-fair">{publishableFair?.value != null ? money(publishableFair.value, fairCurrency) : t('research.informe.noFairValue')}</p>
            {/* Sin cifra, la etiqueta («Sin valor justo») repetía el titular: solo el motivo, legible. */}
            {publishableFair?.value != null ? <p className="text-xs text-gray-400">{publishableFair.label ? valuationSummaryText(publishableFair.label, locale) : ''}{publishableFair.as_of ? ` · ${fmt.formatMarketDate(publishableFair.as_of)}` : ''}</p> : null}
            {publishableFair?.value == null && fair?.reason ? <p className="text-xs text-gray-400" data-testid="informe-fair-reason">{readableMissingReason(valuationSummaryText(fair.reason, locale), locale)}</p> : null}
          </div>
          <div>
            <p className="text-xs text-gray-500">{t('research.informe.fairRange')}</p>
            <p className="mt-1 text-gray-100" data-testid="informe-range">{range ? `${money(range.low, rangeCurrency)} – ${money(range.high, rangeCurrency)}` : na}</p>
            <p className="text-xs text-gray-400">{range ? (range.source === 'thesis' ? t('research.informe.rangeThesis') : t('research.informe.rangeEngine')) : t('research.informe.rangeNone')}</p>
          </div>
          <div>
            <p className="text-xs text-gray-500" data-testid="informe-price-label">{priceLabel}</p>
            <p className="mt-1 text-lg font-semibold text-gray-100" data-testid="informe-price">{money(price, priceCurrency)}</p>
            <p className="text-xs text-gray-400">{[priceIsClose || !priceDate ? null : fmt.formatMarketDate(priceDate), publishableFair?.value != null && !publishableFair.stale && price ? t('research.informe.fairVsPrice', { pct: pct(reportVsPrice(publishableFair.value, fairCurrency, price, priceCurrency)) }) : null].filter(Boolean).join(' · ')}</p>
          </div>
        </div>
        <p className="mt-3 text-xs text-gray-500">{t('research.informe.notARating')}</p>
        <div className="mt-3 flex flex-wrap gap-3 text-sm print:hidden">
          {/* Por historial si se llegó desde la ficha (misma pestaña `?view=` y
              mismo scroll); abierto directamente, enlace a la ficha. */}
          <HistoryBackLink className="inline-flex min-h-[44px] items-center text-teal-300 sm:min-h-0" href={`/research/${enc}`}>{t('research.informe.back')}</HistoryBackLink>
          {thesis ? <a className="inline-flex min-h-[44px] items-center text-teal-300 sm:min-h-0" href={`/api/thesis/${enc}/pdf`} download>{t('research.informe.thesisPdf')}</a> : null}
        </div>
      </header>

      {/* Orden de lectura de un inversor (auditoría 11-nov): conclusión (cabecera) → por qué
          (resumen) → qué puede salir mal (riesgos) → valoración → momento (DCA) → datos de
          mercado y cifras → tesis completa. Antes el resumen quedaba tras dos tablas. */}
      <section aria-labelledby="informe-resumen" className={BOX}>
        <h2 className={H2} id="informe-resumen">{t('research.informe.summary')}</h2>
        {thesis ? (
          <>
            <p className="text-xs text-gray-500">{t('research.informe.thesisVersion', { version: thesis.version, date: thesis.created_at ? fmt.formatMarketDate(thesis.created_at) : na })}</p>
            {thesis.executive_summary ? <p className="mt-2 text-sm leading-relaxed text-gray-200">{cleanThesisText(thesis.executive_summary)}</p> : null}
            <h3 className="mt-4 text-sm font-semibold text-gray-100">{t('research.informe.keyPoints')}</h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-gray-200" data-testid="informe-key-points">
              {thesis.hypothesis ? <li>{cleanThesisText(thesis.hypothesis)}</li> : null}
              {/* Solo próximos: un catalizador ya pasado es historia, no un
                  punto clave a futuro (FICHA-15). Mismo criterio que la ficha. */}
              {upcomingCatalysts(thesis.catalysts ?? [], data.today).map((c, i) => <li key={`c-${i}`}>{c.label ? thesisCatalystLabel(c.label, locale, t) : t('research.informe.catalyst')}{c.date ? ` (${fmt.formatMarketDate(c.date)})` : ''}</li>)}
            </ul>
          </>
        ) : data.thesisReadFailed ? (
          <p role="alert" className="text-sm text-gray-400">{t('research.informe.thesisReadFailed')}</p>
        ) : <p className="text-sm text-gray-400">{t('research.informe.noThesis')}</p>}
        <Link className="mt-3 inline-flex min-h-[44px] items-center text-sm text-teal-300 print:hidden sm:min-h-0" href={`/research/${enc}#tesis-actual`}>{t('research.informe.editThesis')}</Link>
      </section>

      <section aria-labelledby="informe-riesgos" className={BOX}>
        <h2 className={H2} id="informe-riesgos">{t('research.informe.risks')}</h2>
        {risks.criteria.length || risks.sections.length ? (
          <>
            {risks.criteria.length ? <ul className="list-disc space-y-1 pl-5 text-sm text-gray-200" data-testid="informe-risk-criteria">{risks.criteria.map((c, i) => <li key={i}>{cleanThesisText(c)}</li>)}</ul> : null}
            {risks.sections.map((s, i) => <div className="mt-3" key={`r-${i}`}><h3 className="text-sm font-semibold text-gray-100">{s.titulo}</h3>{s.parrafos.map((p, j) => <p className="mt-1 text-sm text-gray-300" key={j}>{cleanThesisText(p)}</p>)}</div>)}
          </>
        ) : <p className="text-sm text-gray-400">{t('research.informe.noRisks')}</p>}
      </section>

      <section aria-labelledby="informe-valoracion" className={BOX}>
        <h2 className={H2} id="informe-valoracion">{t('research.informe.valuation')}</h2>
        {/* A13 H-6: en el informe rige la misma regla que en la ficha: sin valor canónico publicable, el SOTP va plegado como hipótesis. */}
        {honestyLines.length ? <ul className="mb-3 space-y-1 text-xs text-gray-300" data-testid="informe-honesty">{honestyLines.map((line) => <li className="rounded-lg border border-gray-800 bg-gray-900/40 p-2" key={line}>{line}</li>)}</ul> : null}
        {sotp ? <SotpBreakdownView data={sotp} t={t} fmt={fmt} locale={locale} ticker={ticker} editable={false} canonicalPublishable={fair?.publishable === true} /> : <p className="text-sm text-gray-400">{t('research.informe.noSotp')}</p>}
        <Link className="mt-3 inline-flex min-h-[44px] items-center text-sm text-teal-300 print:hidden sm:min-h-0" href={`/research/${enc}?view=valoracion#desglose-partes`}>{t('research.informe.editSotp')}</Link>
      </section>

      {card ? (
        <section aria-labelledby="informe-dca" className={BOX}>
          <h2 className={H2} id="informe-dca">{t('research.informe.dcaTitle')}</h2>
          <DcaWatchCard data={card} ti={t} locale={locale} />
        </section>
      ) : null}

      <section aria-labelledby="informe-mercado" className={BOX}>
        <h2 className={H2} id="informe-mercado">{t('research.informe.marketData')}</h2>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm" data-testid="informe-market">
          <Item label={priceLabel} value={money(price, priceCurrency)} />
          <Item label={t('research.informe.marketCap')} value={big(market?.market_cap, market?.market_cap_currency)} note={marketCapNote(t, market, fmt)} />
          <Item label={t('research.informe.range52w')} value={r52 ? `${money(r52.low, keyStats?.currency)} – ${money(r52.high, keyStats?.currency)}` : na} />
          <Item label={t('research.informe.avgVolume')} value={count(market?.avg_volume)} note={market?.avg_volume ? t('research.informe.avgVolumeNote', { n: market.avg_volume_sessions }) : undefined} />
          <Item label={t('research.informe.shortVolume')} value={shortRatio == null ? na : fmt.formatPercent(shortRatio, { fromRatio: true, digits: 1 })} note={shortRatio == null ? shortVolumeReason(t, shorts, locale) : t('research.informe.shortVolumeNote')} testId="informe-short-volume"
            action={shortRatio == null && shortsNeedsLookup(shorts) ? <Link className="inline-flex min-h-[44px] items-center text-xs text-teal-300 print:hidden sm:min-h-0" href={`/research/${enc}/shorts`} data-testid="informe-short-volume-link">{t('research.informe.shortVolumeLookup')}</Link> : undefined} />
          <Item label={t('research.informe.ev')} value={big(market?.enterprise_value, market?.enterprise_value_currency)} note={market?.enterprise_value == null ? evReason(t, market?.enterprise_value_reason) : t('research.informe.evNote')} />
          <Item label={t('research.informe.sharesOut')} value={count(market?.shares_outstanding?.value)} note={market?.shares_outstanding?.period_end ? fmt.formatMarketDate(market.shares_outstanding.period_end) : undefined} />
          <Item label={t('research.informe.sharesDiluted')} value={count(market?.shares_diluted?.value)} note={ownEstimates && sotp?.result?.shares_diluted ? t('research.informe.sharesSotp', { n: fmt.formatNumber(sotp.result.shares_diluted, { maximumFractionDigits: 1 }) }) : undefined} />
          <Item label={t('research.informe.cash')} value={big(market?.cash?.value, market?.cash?.unit)} />
          <Item label={t('research.informe.debt')} value={big(market?.total_debt?.value, market?.total_debt?.unit)} />
          <AnalystReportNav nav={publishedNav(report)} t={t} fmt={fmt} />
        </dl>
      </section>

      <section aria-labelledby="informe-estimaciones" className={BOX}>
        <h2 className={H2} id="informe-estimaciones">{t('research.informe.estimates')}</h2>
        <PeriodTable t={t} fmt={fmt} big={big} title={t('research.informe.annual')} rows={report?.estimates.annual ?? []} kind="FY" />
        <PeriodTable t={t} fmt={fmt} big={big} title={t('research.informe.quarterly')} rows={report?.estimates.quarterly ?? []} kind="Q" />
        <p className="mt-2 text-xs text-gray-500">{t('research.informe.actualsNote')}</p>
        <ConsensusTable t={t} fmt={fmt} big={big} rows={consensusRows(data.consensus)} unit={report?.estimates.annual.at(-1)?.revenue?.unit ?? market?.currency ?? null} />
        {ownEstimates ? (
          <div className="mt-3 rounded-lg border border-gray-700/60 bg-gray-800/30 p-3 text-sm" data-testid="informe-user-estimates">
            <p className="text-xs font-semibold text-gray-300">{t('research.informe.userEstimates')}</p>
            <p className="mt-1 text-gray-200">{t('research.informe.userEstimatesLine', { year: String(ownEstimates.year), revenue: ownEstimates.revenue === null ? na : `${fmt.formatNumber(ownEstimates.revenue, { maximumFractionDigits: 0 })} M`, ebitda: ownEstimates.ebitda === null ? na : `${fmt.formatNumber(ownEstimates.ebitda, { maximumFractionDigits: 0 })} M` })}</p>
            <p className="mt-1 text-xs text-gray-300/80">{t('research.informe.userEstimatesLabel')}</p>
          </div>
        ) : null}
      </section>

      {sections.length ? (
        <section aria-labelledby="informe-tesis" className={BOX}>
          <h2 className={H2} id="informe-tesis">{t('research.informe.fullThesis')}</h2>
          {sections.map((s, i) => <div className="mt-3 first:mt-0" key={`s-${i}`}><h3 className="text-sm font-semibold text-gray-100">{s.titulo}</h3>{s.parrafos.map((p, j) => <p className="mt-1 text-sm leading-relaxed text-gray-300" key={j}>{cleanThesisText(p)}</p>)}</div>)}
        </section>
      ) : null}

      <footer className="px-1 pb-4 text-xs text-gray-500">{t('research.informe.footer', { date: fmt.formatMarketDate(data.today) })}</footer>
    </article>
  );
}

function Item({ label, value, note, testId, action }: { label: string; value: string; note?: string; testId?: string; action?: ReactNode }) {
  return <div className="min-w-0" data-testid={testId}><dt className="text-xs text-gray-500">{label}</dt><dd className="text-gray-100">{value}</dd>{note ? <dd className="text-xs text-gray-500">{note}</dd> : null}{action ? <dd>{action}</dd> : null}</div>;
}

/** Sin consulta guardada o con la última desfasada: el botón «Actualizar fuente» está en la página de cortos, no aquí. */
function shortsNeedsLookup(shorts: ReportInputs['shorts']): boolean {
  return shorts?.status === 'empty' || shorts?.status === 'stale';
}

/**
 * Volumen en corto N/D: el motivo de la fuente (desfasado, fallo, mercado sin mapeo) o por qué no hay cifra diaria.
 * Sin consulta guardada el backend dice «Usa Actualizar…», pero el Informe no tiene ese botón: se dice el hecho
 * y el enlace lleva a la página de cortos, donde sí está.
 */
function shortVolumeReason(t: T, shorts: ReportInputs['shorts'], locale: Locale): string {
  if (!shorts) return t('research.informe.shortVolumeUnread');
  if (shorts.status === 'empty' && !shorts.data) return t('research.informe.shortVolumeNotQueried');
  if (shorts.reason) return shortsText(shorts.reason, locale);
  return t('research.informe.shortVolumeNoRatio');
}

function evReason(t: T, reason: string | null | undefined): string | undefined {
  switch (reason) {
    case 'missing_cash_or_debt': return t('research.informe.evMissing');
    case 'cash_debt_different_dates': return t('research.informe.evDates');
    case 'currency_mismatch': return t('research.informe.evCurrency');
    case 'price_before_split': return t('research.informe.evPriceBeforeSplit');
    case 'adr_ratio_unknown': return t('research.informe.evAdrRatioUnknown');
    default: return undefined;
  }
}

function cellText(cell: ReportCell, big: (v: number | null | undefined, unit?: string | null) => string): string {
  if (!cell || cell.value == null) return '—';
  const derived = cell.basis === 'pretax_less_net_finance_result_plus_da' || cell.basis === 'pretax_plus_finance_costs_plus_da';
  const marks = `${cell.derived_q4 ? '¹' : ''}${cell.basis === 'source_ebitda' ? '²' : ''}${derived ? '³' : ''}`;
  return `${big(cell.value, cell.unit)}${marks}`;
}

const EBITDA_REASON_KEYS = {
  missing_da: 'research.informe.ebitdaReason.missingDa',
  missing_operating_income: 'research.informe.ebitdaReason.missingOperatingIncome',
  missing_operating_income_and_da: 'research.informe.ebitdaReason.missingBoth',
  unit_mismatch: 'research.informe.ebitdaReason.unitMismatch',
  financial_issuer: 'research.informe.ebitdaReason.financialIssuer',
} as const;

/** Un EBITDA «—» dice por qué (antes BX, TSM o un IFRS sin D&A salían con guiones mudos todos los años). */
function ebitdaReason(t: T, row: ReportPeriod) {
  if (row.ebitda?.value != null || !row.ebitda_reason) return null;
  const key = EBITDA_REASON_KEYS[row.ebitda_reason as keyof typeof EBITDA_REASON_KEYS];
  return key ? <span className="block whitespace-normal text-xs leading-4 text-gray-500" data-testid="informe-ebitda-reason">{t(key)}</span> : null;
}

/** La cifra real enlazada al filing del que sale (si el informe trae su URL). */
function SourcedValue({ cell, text }: { cell: ReportCell; text: string }) {
  const url = cell?.url && /^https?:\/\//.test(cell.url) ? cell.url : null;
  return url ? <a className="underline decoration-dotted underline-offset-2 hover:text-teal-300" href={url} target="_blank" rel="noopener noreferrer">{text}</a> : <>{text}</>;
}

function PeriodTable({ t, fmt, big, title, rows, kind }: { t: T; fmt: Formatters; big: (v: number | null | undefined, unit?: string | null) => string; title: string; rows: ReportPeriod[]; kind: 'FY' | 'Q' }) {
  if (!rows.length) return <p className="mb-2 text-sm text-gray-400">{title}: {t('research.informe.noActuals')}</p>;
  const head = (row: ReportPeriod) => {
    const year = fmt.formatMarketDate(row.period_end, { year: '2-digit', month: 'short' });
    return kind === 'FY' ? t('research.informe.fyHead', { date: year }) : `${row.fiscal_quarter} · ${year}`;
  };
  return (
    <div className="mb-3 overflow-x-auto" role="region" aria-label={title} tabIndex={0}>
      <table className="w-full text-right text-sm">
        <caption className="mb-1 text-left text-xs font-semibold text-gray-400">{title}</caption>
        <thead className="text-xs text-gray-500"><tr>
          <th className="py-1 text-left" scope="col">{t('research.informe.period')}</th>
          <th className="py-1" scope="col">{t('research.informe.revenue')}</th>
          <th className="py-1" scope="col">{t('research.informe.ebitda')}</th>
        </tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr className="border-t border-gray-800" key={row.period_end}>
              <th className="whitespace-nowrap py-1 text-left font-normal text-gray-300" scope="row">{head(row)}</th>
              <td className="whitespace-nowrap py-1 pl-2 text-gray-100"><SourcedValue cell={row.revenue} text={cellText(row.revenue, big)} /></td>
              <td className="whitespace-nowrap py-1 pl-2 text-gray-100"><SourcedValue cell={row.ebitda} text={cellText(row.ebitda, big)} />{ebitdaReason(t, row)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const REACH_KEYS = {
  reachEq: 'research.informe.reachEq',
  reachLt: 'research.informe.reachLt',
  reachGt: 'research.informe.reachGt',
} as const;

const CONSENSUS_SOURCE_KEYS = {
  guia: 'research.informe.consensusSource.guia',
  guia_trimestre_calculado: 'research.informe.consensusSource.guiaTrimestreCalculado',
  guia_ajustada: 'research.informe.consensusSource.guiaAjustada',
  analista_citado: 'research.informe.consensusSource.analistaCitado',
  modelo: 'research.informe.consensusSource.modelo',
  tasa_base: 'research.informe.consensusSource.tasaBase',
} as const;

function ConsensusCellView({ cell, t, fmt, big, unit, eps, mobile = false, shared }: { cell: OwnConsensusCell | null; t: T; fmt: Formatters; big: (v: number | null | undefined, unit?: string | null) => string; unit: string | null; eps: boolean; mobile?: boolean; shared?: string | null }) {
  const Cell = mobile ? 'dd' : 'td';
  if (!cell || cell.status !== 'estimado' || cell.mid == null) {
    // Un motivo que se repite en varias celdas va una sola vez en la nota del consenso.
    if (cell?.reason && cell.reason === shared) return <Cell className={mobile ? 'text-gray-400' : 'py-1 pl-2 text-gray-500'} title={cell.reason}>{t('research.informe.na')}<sup aria-hidden="true">*</sup></Cell>;
    // El motivo del N/D se lee en pantalla también en la tabla de PC (antes solo
    // en el «title», invisible en táctil y sin descubrir con ratón).
    return <Cell className={mobile ? 'text-gray-400' : 'py-1 pl-2 text-gray-500'} title={cell?.reason ?? undefined}>{t('research.informe.na')}{cell?.reason ? <span className={mobile ? 'mt-1 block text-xs leading-5 text-gray-400' : 'block max-w-[16rem] text-xs leading-4 text-gray-400/90'}>{cell.reason}</span> : null}</Cell>;
  }
  // BPA con su divisa (la del ejercicio): «68,82» a secas junto a un precio en
  // US$ invitaba a un PER absurdo cuando la empresa presenta en otra moneda.
  const epsUnit = chartPriceUnit(unit);
  const value = eps
    ? (epsUnit ? fmt.formatMoney(cell.mid / epsUnit.divisor, epsUnit.currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : fmt.formatNumber(cell.mid, { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
    : big(cell.mid, unit);
  const key = CONSENSUS_SOURCE_KEYS[(cell.source ?? '') as keyof typeof CONSENSUS_SOURCE_KEYS];
  const source = key ? t(key) : (cell.source ?? '');
  const url = consensusSourceUrl(cell);
  const reach = eps ? null : baseRateReach(cell.base_rate_check);
  return (
    <Cell className={mobile ? 'min-w-0 text-gray-100 [overflow-wrap:anywhere]' : 'py-1 pl-2 text-gray-100'} title={cell.formula ?? undefined}>
      <span className={mobile ? 'tabular-nums' : 'whitespace-nowrap'}>{value}</span>
      <span className={mobile ? 'block text-xs text-gray-400' : 'block text-xs text-gray-500'}>
        {url ? <a className="underline decoration-dotted hover:text-teal-300" href={url} target="_blank" rel="noopener noreferrer">{source}</a> : source}
      </span>
      {reach ? <span className={mobile ? 'block text-xs text-gray-400' : 'block text-xs text-gray-500'} title={cell.base_rate_check?.formula ?? undefined} data-testid="consensus-base-rate-reach">{t(REACH_KEYS[reach.key], { pct: fmt.formatPercent(reach.share, { digits: 0 }) })}</span> : null}
      {/* La fórmula se abre con un toque: en iPhone no hay «pasar el ratón». */}
      {cell.formula ? (
        <details className={mobile ? 'mt-1 text-xs text-gray-400' : 'mt-0.5 text-xs text-gray-500'} data-testid="consensus-formula">
          <summary className={mobile ? 'inline-flex min-h-[44px] cursor-pointer items-center text-teal-300' : 'cursor-pointer text-teal-300/80'}>{t('research.informe.formula')}</summary>
          <span className="block max-w-[20rem] whitespace-normal text-left [overflow-wrap:anywhere]">{cell.formula}</span>
        </details>
      ) : null}
    </Cell>
  );
}

function ConsensusTable({ t, fmt, big, rows, unit }: { t: T; fmt: Formatters; big: (v: number | null | undefined, unit?: string | null) => string; rows: ConsensusRow[]; unit: string | null }) {
  const title = t('research.informe.consensusTitle');
  if (!rows.length) return <p className="mt-3 text-sm text-gray-400" data-testid="informe-consensus">{title}: {t('research.informe.consensusNone')}</p>;
  // El motivo de N/D más repetido (p. ej. «ninguna fuente … cumple los requisitos») se dice una vez.
  const reasonCount = new Map<string, number>();
  for (const row of rows) for (const c of Object.values(row.cells)) if (c?.reason && (c.status !== 'estimado' || c.mid == null)) reasonCount.set(c.reason, (reasonCount.get(c.reason) ?? 0) + 1);
  const [shared] = [...reasonCount.entries()].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]).map(([r]) => r);
  const head = (row: ConsensusRow) => {
    const date = fmt.formatMarketDate(row.period_end, { year: '2-digit', month: 'short' });
    return row.isYear ? `${t('research.informe.fyHead', { date })}E` : `${row.period.slice(0, 2).toUpperCase()} · ${date}E`;
  };
  return (
    <div className="mt-3 min-w-0" data-testid="informe-consensus">
      <div className="space-y-3 md:hidden print:hidden">
        <h3 className="text-xs font-semibold text-gray-400">{title}</h3>
        {rows.map((row) => (
          <section className="min-w-0 rounded-lg border border-gray-800 p-3 [overflow-wrap:anywhere]" aria-label={`${title} · ${head(row)}`} key={row.period}>
            <h4 className="text-sm font-medium text-gray-200">{head(row)}</h4>
            <dl className="mt-3 space-y-3 text-sm">
              <div><dt className="text-xs text-gray-400">{t('research.informe.revenue')}</dt><ConsensusCellView cell={row.cells.revenue} t={t} fmt={fmt} big={big} unit={unit} eps={false} mobile shared={shared} /></div>
              <div><dt className="text-xs text-gray-400">{t('research.informe.operatingIncome')}</dt><ConsensusCellView cell={row.cells.operating_income} t={t} fmt={fmt} big={big} unit={unit} eps={false} mobile shared={shared} /></div>
              <div><dt className="text-xs text-gray-400">{t('research.informe.eps')}</dt><ConsensusCellView cell={row.cells.eps} t={t} fmt={fmt} big={big} unit={unit} eps mobile shared={shared} /></div>
            </dl>
          </section>
        ))}
      </div>
      <div className="hidden overflow-x-auto md:block print:block" role="region" aria-label={title} tabIndex={0}>
      <table className="w-full text-right text-sm">
        <caption className="mb-1 text-left text-xs font-semibold text-gray-400">{title}</caption>
        <thead className="text-xs text-gray-500"><tr>
          <th className="py-1 text-left" scope="col">{t('research.informe.period')}</th>
          <th className="py-1" scope="col">{t('research.informe.revenue')}</th>
          <th className="py-1" scope="col">{t('research.informe.operatingIncome')}</th>
          <th className="py-1" scope="col">{t('research.informe.eps')}</th>
        </tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr className="border-t border-gray-800" key={row.period}>
              <th className="whitespace-nowrap py-1 text-left font-normal text-gray-300" scope="row">{head(row)}</th>
              <ConsensusCellView cell={row.cells.revenue} t={t} fmt={fmt} big={big} unit={unit} eps={false} shared={shared} />
              <ConsensusCellView cell={row.cells.operating_income} t={t} fmt={fmt} big={big} unit={unit} eps={false} shared={shared} />
              <ConsensusCellView cell={row.cells.eps} t={t} fmt={fmt} big={big} unit={unit} eps shared={shared} />
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {shared ? <p className="mt-1 text-xs text-gray-400/90" data-testid="consensus-common-reason">{t('research.informe.consensusSharedReason', { reason: shared })}</p> : null}
      <p className="mt-1 text-xs text-gray-500">{t('research.informe.consensusNote')}</p>
    </div>
  );
}

function marketCapNote(t: T, market: NonNullable<ReportInputs['report']>['market'] | undefined, fmt: { formatMarketDate: (d: string) => string }): string | undefined {
  const notes: string[] = [];
  if (market?.market_cap_reason === 'price_before_split') notes.push(t('research.informe.evPriceBeforeSplit'));
  else if (market?.market_cap_reason === 'adr_ratio_unknown') notes.push(t('research.informe.evAdrRatioUnknown'));
  else if (market?.market_cap != null && market.market_cap_as_of) notes.push(t('research.informe.marketCapAsOf', { date: fmt.formatMarketDate(market.market_cap_as_of) }));
  if (market?.market_cap_basis === 'shares_diluted') notes.push(t('research.informe.marketCapDiluted'));
  if (market?.market_cap != null && market.market_cap_adr_ratio) notes.push(t('research.informe.marketCapAdr', { ratio: market.market_cap_adr_ratio }));
  return notes.length ? notes.join(' · ') : undefined;
}
