import { Suspense, use } from 'react';
import { benchmarkComponentLabel } from '@/lib/portfolio/benchmark-component-label';
import { contributionShareToShow, isPartialContribution, missingReasonCounts } from '@/lib/portfolio/contribution-display';
import { benchmarkComparison, benchmarkContext } from '@/lib/portfolio/benchmark-context';
import {
  BENCHMARK_COMPONENTS,
  BENCHMARK_PRESETS,
  customBenchmarkSpec,
  parseBenchmarkSpec,
  type BenchmarkGroup,
} from '@/lib/portfolio/benchmark-catalog';
import { updateBenchmarkPreference } from '@/lib/actions/benchmark.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import type { TradingHorizon } from '@/lib/profile/horizon';
import type { Metadata } from 'next';
import { xirrUnavailableReason } from '@/lib/research/xirr-status';
import { etiquetaComponenteAtribucion } from '@/lib/labels';
import Link from 'next/link';
import { ArrowLeft, AlertTriangle } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Panel } from '@/components/ui/panel';
import { InfoTip } from '@/components/ui/info-tip';
import { PlainSummary } from '@/components/ui/experience-mode';
import { topWeightIndices } from '@/lib/portfolio/correlation-cap';
import { etfFundPairOverlaps } from '@/lib/portfolio/etf-overlap';
import { correlationSummary } from '@/lib/portfolio/correlation-summary';
import { PORTFOLIO_ROWS_CAP, capRowsByMagnitude } from '@/lib/portfolio/row-cap';
import BackendOffline from '@/components/system/BackendOffline';
import { getPortfolioIntelligence, getPortfolioRiskMatrix, type PortfolioIntelligence, type PortfolioRiskMatrix } from '@/lib/actions/research-tools.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT, getFormat } from '@/lib/i18n/server';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import type { Formatters } from '@/lib/format';



const LEDGER_LABEL_KEYS = {
  missing_ledger: 'portfolio.intelligence.ledger_missing_ledger',
  incomplete_ledger: 'portfolio.intelligence.ledger_incomplete_ledger',
  missing_fx: 'portfolio.intelligence.ledger_missing_fx',
  missing_start_price: 'portfolio.intelligence.ledger_missing_start_price',
  missing_start_fx: 'portfolio.intelligence.ledger_missing_start_fx',
  missing_end_value: 'portfolio.intelligence.ledger_missing_end_value',
} as const;
const LEDGER_REASON_KEYS = Object.keys(LEDGER_LABEL_KEYS) as Array<keyof typeof LEDGER_LABEL_KEYS>;

const ATTRIBUTION_ND_LABEL_KEYS = {
  fundamental_growth: 'portfolio.intelligence.attrNd_fundamental_growth',
  multiple: 'portfolio.intelligence.attrNd_multiple',
  dividends: 'portfolio.intelligence.attrNd_dividends',
  fees: 'portfolio.intelligence.attrNd_fees',
  taxes: 'portfolio.intelligence.attrNd_taxes',
  buybacks: 'portfolio.intelligence.attrNd_buybacks',
  dilution: 'portfolio.intelligence.attrNd_dilution',
  fx: 'portfolio.intelligence.attrNd_fx',
  sizing: 'portfolio.intelligence.attrNd_sizing',
} as const;
const ATTRIBUTION_ND_KEYS = Object.keys(ATTRIBUTION_ND_LABEL_KEYS) as Array<keyof typeof ATTRIBUTION_ND_LABEL_KEYS>;

// Portfolio X-ray rules (idea from Ghostfolio's X-ray report). Literal keys so the i18n
// checker sees every text; an unknown rule or status falls back to «sin datos».
const XRAY_LABEL_KEYS: Record<string, { aviso: TranslationKey; ok: TranslationKey }> = {
  posicion_unica: { aviso: 'portfolio.intelligence.xrayPosicionUnicaAviso', ok: 'portfolio.intelligence.xrayPosicionUnicaOk' },
  divisa_unica: { aviso: 'portfolio.intelligence.xrayDivisaUnicaAviso', ok: 'portfolio.intelligence.xrayDivisaUnicaOk' },
  sector_unico: { aviso: 'portfolio.intelligence.xraySectorUnicoAviso', ok: 'portfolio.intelligence.xraySectorUnicoOk' },
  pais_unico: { aviso: 'portfolio.intelligence.xrayPaisUnicoAviso', ok: 'portfolio.intelligence.xrayPaisUnicoOk' },
  solapamiento_indirecto: { aviso: 'portfolio.intelligence.xraySolapamientoAviso', ok: 'portfolio.intelligence.xraySolapamientoOk' },
  cuenta_unica: { aviso: 'portfolio.intelligence.xrayCuentaUnicaAviso', ok: 'portfolio.intelligence.xrayCuentaUnicaOk' },
  precio_obsoleto: { aviso: 'portfolio.intelligence.xrayPrecioObsoletoAviso', ok: 'portfolio.intelligence.xrayPrecioObsoletoOk' },
  efectivo_ocioso: { aviso: 'portfolio.intelligence.xrayEfectivoOciosoAviso', ok: 'portfolio.intelligence.xrayEfectivoOciosoOk' },
};

// Etiqueta del horizonte guardado en el perfil, reutilizada de Ajustes.
// Claves literales para que el guard i18n las vea como usadas.
const HORIZON_LABEL_KEYS: Record<TradingHorizon, TranslationKey> = {
  intradia: 'settings.horizon.options.intradia',
  corto: 'settings.horizon.options.corto',
  medio: 'settings.horizon.options.medio',
  largo: 'settings.horizon.options.largo',
};

// Etiquetas de cada referencia elegible. Claves literales para que el
// guard i18n las vea como usadas; un id desconocido cae al label del backend.
const BENCHMARK_PRESET_LABEL_KEYS: Record<string, TranslationKey> = {
  sp500: 'portfolio.intelligence.benchmarkPreset_sp500',
  nasdaq100: 'portfolio.intelligence.benchmarkPreset_nasdaq100',
  msci_world: 'portfolio.intelligence.benchmarkPreset_msci_world',
  msci_acwi: 'portfolio.intelligence.benchmarkPreset_msci_acwi',
  msci_emerging: 'portfolio.intelligence.benchmarkPreset_msci_emerging',
  msci_europe: 'portfolio.intelligence.benchmarkPreset_msci_europe',
  msci_eurozone: 'portfolio.intelligence.benchmarkPreset_msci_eurozone',
  eurostoxx50: 'portfolio.intelligence.benchmarkPreset_eurostoxx50',
  ibex35: 'portfolio.intelligence.benchmarkPreset_ibex35',
  renta_fija_euro: 'portfolio.intelligence.benchmarkPreset_renta_fija_euro',
  renta_fija_global_eur: 'portfolio.intelligence.benchmarkPreset_renta_fija_global_eur',
  renta_fija_eeuu: 'portfolio.intelligence.benchmarkPreset_renta_fija_eeuu',
  tesoro_largo: 'portfolio.intelligence.benchmarkPreset_tesoro_largo',
  corporativa_eeuu: 'portfolio.intelligence.benchmarkPreset_corporativa_eeuu',
  alto_rendimiento: 'portfolio.intelligence.benchmarkPreset_alto_rendimiento',
  oro: 'portfolio.intelligence.benchmarkPreset_oro',
  global_60_40: 'portfolio.intelligence.benchmarkPreset_global_60_40',
  global_80_20: 'portfolio.intelligence.benchmarkPreset_global_80_20',
  global_40_60: 'portfolio.intelligence.benchmarkPreset_global_40_60',
  europeo_60_40: 'portfolio.intelligence.benchmarkPreset_europeo_60_40',
  conservador_20_80: 'portfolio.intelligence.benchmarkPreset_conservador_20_80',
  mundo_emergentes: 'portfolio.intelligence.benchmarkPreset_mundo_emergentes',
  permanente: 'portfolio.intelligence.benchmarkPreset_permanente',
  all_weather: 'portfolio.intelligence.benchmarkPreset_all_weather',
};
const BENCHMARK_GROUP_LABEL_KEYS: Record<BenchmarkGroup, TranslationKey> = {
  equity: 'portfolio.intelligence.benchmarkGroupEquity',
  europe: 'portfolio.intelligence.benchmarkGroupEurope',
  bonds: 'portfolio.intelligence.benchmarkGroupBonds',
  blend: 'portfolio.intelligence.benchmarkGroupBlend',
};
const BENCHMARK_GROUPS: BenchmarkGroup[] = ['equity', 'europe', 'bonds', 'blend'];

// Atribución contable: componentes en orden de lectura y motivos de «sin
// datos» (claves literales para el checker i18n; lo desconocido es N/D).
const ACCOUNTING_COMPONENT_KEYS = [
  ['selection', 'portfolio.intelligence.accountingSelection'],
  ['entry_exit', 'portfolio.intelligence.accountingEntryExit'],
  ['fx', 'portfolio.intelligence.accountingFx'],
  ['dividends', 'portfolio.intelligence.accountingDividends'],
  ['fees', 'portfolio.intelligence.accountingFees'],
  ['taxes', 'portfolio.intelligence.accountingTaxes'],
] as const;

const ACCOUNTING_REASON_LABEL_KEYS = {
  missing_ledger: 'portfolio.intelligence.accountingReason_missing_ledger',
  incomplete_ledger: 'portfolio.intelligence.accountingReason_incomplete_ledger',
  missing_start_price: 'portfolio.intelligence.accountingReason_missing_start_price',
  missing_start_fx: 'portfolio.intelligence.accountingReason_missing_start_fx',
  missing_end_value: 'portfolio.intelligence.accountingReason_missing_end_value',
  missing_end_fx: 'portfolio.intelligence.accountingReason_missing_end_fx',
  ambiguous_cash: 'portfolio.intelligence.accountingReason_ambiguous_cash',
  unclassified_cash: 'portfolio.intelligence.accountingReason_unclassified_cash',
  oversell: 'portfolio.intelligence.accountingReason_oversell',
  foreign_currency_trade: 'portfolio.intelligence.accountingReason_foreign_currency_trade',
} as const;
const ACCOUNTING_REASON_KEYS = Object.keys(ACCOUNTING_REASON_LABEL_KEYS) as Array<keyof typeof ACCOUNTING_REASON_LABEL_KEYS>;

function accountingReasonLabel(ti: TFunction, key: string): string {
  return (ACCOUNTING_REASON_KEYS as readonly string[]).includes(key)
    ? ti(ACCOUNTING_REASON_LABEL_KEYS[key as keyof typeof ACCOUNTING_REASON_LABEL_KEYS])
    : ti('portfolio.intelligence.accountingReasonFallback');
}

const RM_REASON_LABEL_KEYS = {
  insufficient_history: 'portfolio.intelligence.rmReasonInsufficient',
  fx_history_insufficient: 'portfolio.intelligence.rmReasonFx',
  no_valuation: 'portfolio.intelligence.rmReasonNoValuation',
  valuation_hold: 'portfolio.intelligence.rmReasonValuationHold',
  short_position: 'portfolio.intelligence.rmReasonShort',
  zero_value: 'portfolio.intelligence.rmReasonZero',
  calendar_misaligned: 'portfolio.intelligence.rmReasonCalendar',
} as const;
const RM_REASON_KEYS = Object.keys(RM_REASON_LABEL_KEYS) as Array<keyof typeof RM_REASON_LABEL_KEYS>;

const RM_WARNING_LABEL_KEYS = {
  fx_conversion: 'portfolio.intelligence.rmWarnFx',
  pairwise_fallback: 'portfolio.intelligence.rmWarnFallback',
} as const;
const RM_WARNING_KEYS = Object.keys(RM_WARNING_LABEL_KEYS) as Array<keyof typeof RM_WARNING_LABEL_KEYS>;

function rmReasonLabel(ti: TFunction, key: string): string {
  return (RM_REASON_KEYS as readonly string[]).includes(key)
    ? ti(RM_REASON_LABEL_KEYS[key as keyof typeof RM_REASON_LABEL_KEYS])
    : ti('portfolio.intelligence.rmReasonFallback');
}

function xrayLabelKey(id: string, status: string): TranslationKey {
  const keys = XRAY_LABEL_KEYS[id];
  if (!keys || (status !== 'aviso' && status !== 'ok')) return 'portfolio.intelligence.xraySinDatos';
  return keys[status];
}

type LedgerReason = keyof typeof LEDGER_LABEL_KEYS;
type AttributionNdReason = keyof typeof ATTRIBUTION_ND_LABEL_KEYS;

function ledgerReasonLabel(ti: TFunction, key: string): string {
  const reason: LedgerReason = (LEDGER_REASON_KEYS as readonly string[]).includes(key) ? (key as LedgerReason) : 'missing_ledger';
  return (LEDGER_REASON_KEYS as readonly string[]).includes(key)
    ? ti(LEDGER_LABEL_KEYS[reason])
    : ti('portfolio.intelligence.ledger_fallback');
}

function attributionNdLabel(ti: TFunction, key: string): string {
  return (ATTRIBUTION_ND_KEYS as readonly string[]).includes(key)
    ? ti(ATTRIBUTION_ND_LABEL_KEYS[key as AttributionNdReason])
    : ti('portfolio.intelligence.attrNd_fallback');
}

/** Celda de atribución: N/D con el motivo VISIBLE bajo la cifra, no solo
 * en el title (invisible en táctil y para quien no pasa el ratón), en vez
 * de un 0,0 % inventado. */
function attributionCell(ti: TFunction, f: Formatters, value: number | null, key: string) {
  if (value === null) {
    const na = ti('common.na');
    const reason = attributionNdLabel(ti, key);
    return (
      <span title={ti('portfolio.intelligence.attrNdTitle', { na, reason })}>
        {na}
        <span className="block text-xs font-normal text-gray-500">{reason}</span>
      </span>
    );
  }
  return f.formatPercent(value, { digits: 1 });
}

/** Una sola tabla por matriz: la misma selección rige ambos ejes.
 * La cabecera superior y la primera columna siguen visibles al desplazarse. */
function CorrelationMatrix({ label, caption, axis, tickers, cell, ratio, na }: {
  label: string;
  caption: string;
  axis: string;
  tickers: string[];
  cell: (left: string, right: string, row: number, column: number) => { value: number | null | undefined; title?: string };
  ratio: (value: number) => string;
  na: string;
}) {
  return (
    <div aria-label={label} className="scroll-affordance-x mt-4 overflow-x-auto [contain:layout_paint] -mx-3 max-h-[min(60dvh,36rem)] overflow-y-auto sm:mx-0" role="region" tabIndex={0}>
      <table className="w-max min-w-full border-separate border-spacing-0 text-sm tabular-nums">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th className="sticky top-0 left-0 z-20 bg-surface-1 p-2" scope="col"><span className="sr-only">{axis}</span></th>
            {tickers.map((ticker) => (
              <th className="sticky top-0 z-10 max-w-[min(34vw,10rem)] bg-surface-1 p-2 text-gray-300 wrap-anywhere" key={ticker} scope="col">{ticker}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {tickers.map((left, row) => (
            <tr key={left}>
              <th className="sticky left-0 z-10 max-w-[min(34vw,10rem)] bg-surface-1 p-2 text-left font-medium text-gray-300 wrap-anywhere" scope="row">{left}</th>
              {tickers.map((right, column) => {
                const { value, title } = cell(left, right, row, column);
                const backgroundColor = value == null ? 'transparent' : value >= 0
                  ? `rgb(13 148 136 / ${Math.abs(value) * 0.35})`
                  : `rgb(239 68 68 / ${Math.abs(value) * 0.35})`;
                return (
                  <td className="min-w-14 border border-gray-900 p-2 text-center whitespace-nowrap text-gray-300 sm:min-w-16" key={right} title={title} style={{ backgroundColor }}>
                    {value == null ? na : ratio(value)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const ti = await getT();
  return {
    title: ti('portfolio.intelligence.metaTitle'),
    description: ti('portfolio.intelligence.metaDescription'),
  };
}


export default async function PortfolioIntelligencePage({ searchParams }: { searchParams: Promise<{ years?: string; contribucion?: string; atribucion?: string; benchmark?: string; bc1?: string; bw1?: string; bc2?: string; bw2?: string; bc3?: string; bw3?: string; bc4?: string; bw4?: string; bc5?: string; bw5?: string }> }) {
  const ti = await getT();
  const f = await getFormat();
  const na = ti('common.na');
  /** Porcentaje ligado al locale. `null` es "sin dato" (NA), `0` es un 0,00 % legítimo. */
  const pct = (value: number | null) => f.formatPercent(value, { digits: 1 });
  /** Ratio ligado al locale (Sharpe, Beta, Calmar…). `null` es "sin dato" (NA). */
  const ratio = (value: number | null) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const query = await searchParams;
  const years = Math.max(1, Math.min(20, Number(query.years) || 5));
  // Referencia de comparación: manda la combinación a medida del formulario,
  // luego el preset de la URL, luego la guardada en el perfil y, si no hay
  // ninguna, el S&P 500 de siempre. Una petición inválida se declara y se
  // cae a la guardada/S&P 500, nunca a otra referencia en silencio.
  const sessionUser = await requireAuthenticatedUser().catch(() => null);
  const horizon = sessionUser?.tradingHorizon ?? null;
  const savedBenchmark = sessionUser?.benchmarkPreference ?? null;
  const customRows = [1, 2, 3, 4, 5].map((n) => ({
    symbol: query[`bc${n}` as keyof typeof query],
    weight: query[`bw${n}` as keyof typeof query],
  }));
  const customRequested = customRows.some((row) => row.symbol || row.weight);
  const requestedBenchmark = customRequested
    ? customBenchmarkSpec(customRows)
    : query.benchmark
      ? (parseBenchmarkSpec(query.benchmark)?.spec ?? null)
      : null;
  const benchmarkInvalid = Boolean(customRequested || query.benchmark) && requestedBenchmark === null;
  const benchmarkSpec = requestedBenchmark ?? savedBenchmark ?? 'sp500';
  const parsedBenchmark = parseBenchmarkSpec(benchmarkSpec);
  // Cada tabla se expande por su propio parámetro; los enlaces conservan el de la otra y los años.
  const baseHref = `/portfolio/intelligence?years=${years}&benchmark=${encodeURIComponent(benchmarkSpec)}`;
  const contributionExpanded = query.contribucion === 'todas' ? '&contribucion=todas' : '';
  const attributionExpanded = query.atribucion === 'todas' ? '&atribucion=todas' : '';
  // Sin este catch, un backend apagado (o un 5xx al calcular la analítica)
  // subía al ErrorBoundary global y el usuario se quedaba con una pantalla de
  // "se produjo un error inesperado" sin saber que era algo temporal.
  let data: PortfolioIntelligence;
  const retryHref = `${baseHref}${contributionExpanded}${attributionExpanded}`;
  // Start concurrently, but don't make the returns wait for the lower risk panel.
  const riskResult = getPortfolioRiskMatrix().then(
    (matrix) => ({ matrix } as const),
    (error: unknown) => ({ error } as const),
  );
  try {
    data = await getPortfolioIntelligence(years, benchmarkSpec);
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return <BackendOffline feature={ti('portfolio.intelligence.featureName')} retryHref={retryHref} />;
    }
    throw error;
  }
  const allTickers = Object.keys(data.risk.correlations);
  const attributionWeight = new Map(data.attribution.positions.map((row) => [row.ticker, row.weight]));
  const contribution = capRowsByMagnitude(data.ledger_contribution.positions, (row) => row.contribution_pnl, query.contribucion === 'todas');
  const attributionRows = capRowsByMagnitude(data.attribution.positions, (row) => row.weight, query.atribucion === 'todas');
  const tickers = topWeightIndices(allTickers.map((ticker) => attributionWeight.get(ticker))).map((i) => allTickers[i]);
  // Cada respuesta lleva su propia fecha de corte. Nunca usar la de la otra matriz.
  const matrixDate = (date: string) => date ? (
    <time className="text-sm text-gray-400 tabular-nums" dateTime={date}>{f.formatMarketDate(date)}</time>
  ) : null;
  // Perfil y divisa de la comparativa: el horizonte y la referencia guardada
  // salen de la sesión ya cargada; la divisa base, de la respuesta. Si la
  // sesión no resuelve, se pinta sin adaptar, nunca con un perfil supuesto.
  const benchmarkCtx = benchmarkContext({
    symbol: data.benchmark.symbol,
    baseCurrency: data.base_currency,
    horizon,
    components: data.benchmark.components ?? parsedBenchmark?.components,
  });
  const benchmarkLabel = BENCHMARK_PRESET_LABEL_KEYS[data.benchmark.benchmark_id ?? '']
    ? ti(BENCHMARK_PRESET_LABEL_KEYS[data.benchmark.benchmark_id ?? ''])
    : (data.benchmark.label || data.benchmark.symbol);
  const benchmarkComponents = data.benchmark.components ?? [];
  const { portfolioCurrency, portfolioInBase, benchmarkConverted, comparable } =
    benchmarkComparison(benchmarkCtx, data.benchmark);
  const hasPriceIndexComponent = benchmarkComponents.some((component) => !component.total_return);
  return <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <header className="flex flex-col gap-4 border-b border-gray-800 pb-5 md:flex-row md:items-end"><div><Button asChild className="mb-4" size="sm" variant="ghost"><Link href="/portfolio"><ArrowLeft aria-hidden="true" className="h-4 w-4" />{ti('portfolio.intelligence.backToPortfolio')}</Link></Button><p className="text-sm font-semibold uppercase text-teal-300">{ti('portfolio.intelligence.kicker')}</p><h1 className="mt-1 flex items-center gap-1 text-3xl font-bold text-gray-100">{ti('portfolio.intelligence.title')}<InfoTip label={ti('portfolio.intelligence.title')}><p>{ti('portfolio.intelligence.subtitlePrefix')}<Link className="text-teal-300 underline underline-offset-2 hover:text-teal-200" href="/risk">{ti('portfolio.intelligence.subtitleLink')}</Link>.</p></InfoTip></h1></div><form aria-label={ti('portfolio.intelligence.filterFormAria')} className="flex flex-wrap items-end gap-2 md:ml-auto" method="get"><div><label className="mb-1 block text-xs text-gray-400" htmlFor="intelligence-years">{ti('portfolio.intelligence.yearsLabel')}</label><Input id="intelligence-years" className="min-h-11 w-24" max="20" min="1" name="years" defaultValue={years} type="number" inputMode="numeric" /><input name="benchmark" type="hidden" value={benchmarkSpec} /></div><Button type="submit">{ti('portfolio.intelligence.apply')}</Button></form></header>
    <section className={`rounded-xl border p-4 ${data.performance.twr_is_exact ? 'border-teal-900/60 bg-teal-950/20' : 'border-gray-700/60 bg-gray-800/20'}`}><div className="flex items-start gap-3"><AlertTriangle aria-hidden="true" className={`mt-0.5 h-5 w-5 shrink-0 ${data.performance.twr_is_exact ? 'text-teal-300' : 'text-gray-400'}`} /><div><h2 className={`font-semibold ${data.performance.twr_is_exact ? 'text-teal-200' : 'text-gray-300'}`}>{data.performance.twr_is_exact ? ti('portfolio.intelligence.twrExactTitle') : ti('portfolio.intelligence.twrIndicativeTitle')}</h2><p className="mt-1 text-sm leading-6 text-gray-400">{data.performance.twr_is_exact ? ti('portfolio.intelligence.twrExactBody', { n: data.coverage.snapshot_returns }) : ti('portfolio.intelligence.twrIndicativeBody')}{ti('portfolio.intelligence.attributionNote')}{data.performance.twr_is_exact ? '' : ti('portfolio.intelligence.notComparable', { years: data.horizon_years })}{data.performance.xirr === null ? ti('portfolio.intelligence.xirrSuffix', { na, reason: xirrUnavailableReason(data.performance.trace?.status, ti) }) : ''}</p></div></div></section>
    <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{[[data.performance.twr_is_exact ? ti('portfolio.intelligence.kpiTwrDaily') : ti('portfolio.intelligence.kpiTwrIndicative'), pct(data.performance.twr)], [ti('portfolio.intelligence.kpiXirr'), pct(data.performance.xirr)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.kpiMaxDrawdown') : ti('portfolio.intelligence.kpiMaxDrawdownIndicative'), pct(data.risk.max_drawdown)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.kpiSharpe') : ti('portfolio.intelligence.kpiSharpeIndicative'), ratio(data.risk.sharpe)]].map(([label, value]) => <div className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={label}><div className="text-xs font-semibold uppercase text-gray-500">{label}</div><div className="mt-2 text-2xl font-semibold text-gray-100">{value}</div></div>)}</section>
    {/*
        Once métricas en la primera rejilla eran once cosas que leer antes de
        llegar a nada. Quedan las cuatro que resumen el resultado (retorno,
        dinero, caída y calidad del retorno) y las otras siete se plegan: están
        calculadas y siguen a un clic, no desaparecen.
    */}
    <Panel collapsible defaultOpen={false} description={ti('portfolio.intelligence.advancedDescription')} title={ti('portfolio.intelligence.advancedTitle')}>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{[[data.performance.twr_is_exact ? ti('portfolio.intelligence.metricAnnualized') : ti('portfolio.intelligence.metricAnnualizedIndicative'), pct(data.performance.annualized_return)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricVolatility') : ti('portfolio.intelligence.metricVolatilityIndicative'), pct(data.risk.volatility)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricSortino') : ti('portfolio.intelligence.metricSortinoIndicative'), ratio(data.risk.sortino)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricVar') : ti('portfolio.intelligence.metricVarIndicative'), pct(data.risk.var_95)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricCvar') : ti('portfolio.intelligence.metricCvarIndicative'), pct(data.risk.cvar_95)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricVar99') : ti('portfolio.intelligence.metricVar99Indicative'), pct(data.risk.var_99 ?? null)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricCvar99') : ti('portfolio.intelligence.metricCvar99Indicative'), pct(data.risk.cvar_99 ?? null)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricCalmar') : ti('portfolio.intelligence.metricCalmarIndicative'), ratio(data.risk.calmar)], [data.performance.twr_is_exact ? ti('portfolio.intelligence.metricBeta') : ti('portfolio.intelligence.metricBetaIndicative'), comparable ? ratio(data.risk.beta) : na]].map(([label, value]) => <div className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={label}><div className="text-xs font-semibold uppercase text-gray-500">{label}</div><div className="mt-2 text-xl font-semibold text-gray-100">{value}</div></div>)}</div>
    </Panel>
    {/*
        Las exposiciones por sector, país, divisa y factor se pintaban aquí y en
        /risk, que es donde el motor las calcula y donde se disparan las alertas
        de concentración. Aquí solo queda el resumen numérico que hace falta
        para leer el riesgo, con la salida al sitio único.
    */}
    <Panel
      actions={<Link className="inline-flex min-h-11 items-center text-sm text-teal-300 hover:text-teal-200" href="/risk">{ti('portfolio.intelligence.concentrationAction')}</Link>}
      description={ti('portfolio.intelligence.concentrationDescription')}
      title={ti('portfolio.intelligence.concentrationTitle')}
    >
      <div className="grid gap-3 text-sm sm:grid-cols-3">
        <div className="flex justify-between gap-3"><span className="text-gray-400">{ti('portfolio.intelligence.top1')}</span><span className="text-gray-200">{pct(data.concentration.top_1)}</span></div>
        <div className="flex justify-between gap-3"><span className="text-gray-400">{ti('portfolio.intelligence.top5')}</span><span className="text-gray-200">{pct(data.concentration.top_5)}</span></div>
        <div className="flex justify-between gap-3"><span className="text-gray-400">{ti('portfolio.intelligence.herfindahl')}</span><span className="text-gray-200">{f.formatNumber(data.concentration.herfindahl, { minimumFractionDigits: 3, maximumFractionDigits: 3 })}</span></div>
      </div>
      {data.lookthrough && data.lookthrough.funds.length > 0 ? (
        <div className="mt-4 border-t border-gray-800 pt-3 text-sm">
          <p className="mb-2 text-gray-300">{ti('portfolio.intelligence.lookthroughTitle')}</p>
          <p className="text-gray-400">{ti('portfolio.intelligence.lookthroughScope')}</p>
          {data.lookthrough.funds.some((fund) => fund.status === 'fresco' && typeof fund.covered_pct === 'number') ? (
            <ul className="mt-2 space-y-1 text-gray-400">
              {data.lookthrough.funds.filter((fund) => fund.status === 'fresco' && typeof fund.covered_pct === 'number').map((fund) => (
                <li key={fund.ticker}>{ti('portfolio.intelligence.lookthroughCoverage', {
                  ticker: fund.ticker,
                  percent: f.formatPercent(fund.covered_pct, { fromRatio: false, digits: 1 }),
                })}</li>
              ))}
            </ul>
          ) : null}
          {data.lookthrough.funds.some((fund) => fund.status !== 'fresco') ? (
            <p className="mt-2 text-gray-400">
              {ti('portfolio.intelligence.lookthroughPartial', {
                funds: data.lookthrough.funds.filter((fund) => fund.status !== 'fresco').map((fund) => fund.ticker).join(', '),
              })}
            </p>
          ) : null}
          {data.lookthrough.overlaps.length > 0 ? (
            <ul className="space-y-1">
              {data.lookthrough.overlaps.slice(0, 5).map((overlap) => (
                <li className="text-gray-400" key={overlap.ticker}>
                  {ti('portfolio.intelligence.lookthroughLine', {
                    ticker: overlap.ticker,
                    direct: pct(overlap.direct),
                    indirect: pct(overlap.indirect),
                    total: pct(overlap.total),
                    funds: overlap.sources.map((source) => source.fund).join(', '),
                  })}
                </li>
              ))}
            </ul>
          ) : data.lookthrough.status !== 'sin_datos' ? (
            <p className="text-gray-400">{ti('portfolio.intelligence.lookthroughNone')}</p>
          ) : null}
          {etfFundPairOverlaps(data.lookthrough.overlaps).length > 0 ? (
            <ul className="mt-2 space-y-1">
              {etfFundPairOverlaps(data.lookthrough.overlaps).map((pair) => (
                <li className="text-gray-400" key={`${pair.fundA}-${pair.fundB}`}>
                  {ti('portfolio.intelligence.lookthroughPair', {
                    fundA: pair.fundA,
                    fundB: pair.fundB,
                    count: pair.common,
                    percent: f.formatPercent(pair.overlapPct, { fromRatio: false, digits: 1 }),
                  })}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {data.xray && data.xray.length > 0 ? (
        <div className="mt-4 border-t border-gray-800 pt-3 text-sm">
          <p className="mb-2 text-gray-300">{ti('portfolio.intelligence.xrayTitle')}</p>
          <ul className="space-y-1">
            {data.xray.map((rule) => (
              <li className={rule.status === 'aviso' ? `flex items-start gap-2 ${rule.severity === 'high' ? 'text-red-300' : 'text-teal-200'}` : 'flex items-start gap-2 text-gray-400'} key={rule.id}>
                {rule.status === 'aviso' ? <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" /> : null}
                <span>
                  {rule.value == null
                    ? ti('portfolio.intelligence.xraySinDatos')
                    : ti(rule.id === 'cuenta_unica' && rule.status === 'ok' && rule.value > rule.threshold
                        ? 'portfolio.intelligence.xrayCuentaUnicaSola'
                        : xrayLabelKey(rule.id, rule.status), {
                        subject: rule.subject ?? '',
                        value: rule.unit === 'days' ? f.formatNumber(rule.value, { maximumFractionDigits: 0 }) : pct(rule.value),
                        threshold: rule.unit === 'days' ? f.formatNumber(rule.threshold, { maximumFractionDigits: 0 }) : pct(rule.threshold),
                      })}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <p className="mt-4 border-t border-gray-800 pt-3 text-gray-500">{data.coverage.positions === 0 ? ti('portfolio.intelligence.coverageNone') : ti('portfolio.intelligence.coverageLine', { withHistory: data.coverage.positions_with_price_history, positions: data.coverage.positions, fullHorizon: data.coverage.positions_with_full_horizon, positions2: data.coverage.positions, years: data.horizon_years, percent: f.formatPercent(data.coverage.price_history_window_percent, { fromRatio: false, digits: 0 }) })}</p>
    </Panel>
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5"><div className="flex flex-col gap-2 md:flex-row md:items-center"><h2 className="font-semibold text-gray-100">{ti('portfolio.intelligence.benchmarkTitle', { symbol: data.benchmark.symbol })}</h2>{data.benchmark.status !== 'calculated' ? <Badge className="md:ml-auto" variant="outline">{data.benchmark.status === 'missing_benchmark' ? ti('portfolio.intelligence.benchmarkMissing') : ti('portfolio.intelligence.benchmarkOverlap', { n: data.benchmark.observations })}</Badge> : null}</div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <form aria-label={ti('portfolio.intelligence.benchmarkChooseLabel')} className="flex flex-wrap items-end gap-2" method="get">
          <input name="years" type="hidden" value={years} />
          <div className="min-w-64 flex-1">
            <label className="mb-1 block text-xs text-gray-400" htmlFor="benchmark-preset">{ti('portfolio.intelligence.benchmarkChooseLabel')}</label>
            <select className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" defaultValue={parsedBenchmark?.id === 'custom' ? 'sp500' : benchmarkSpec} id="benchmark-preset" name="benchmark">
              {BENCHMARK_GROUPS.map((group) => (
                <optgroup key={group} label={ti(BENCHMARK_GROUP_LABEL_KEYS[group])}>
                  {BENCHMARK_PRESETS.filter((preset) => preset.group === group).map((preset) => (
                    <option key={preset.id} value={preset.id}>{ti(BENCHMARK_PRESET_LABEL_KEYS[preset.id])}</option>
                  ))}
                </optgroup>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">{ti('portfolio.intelligence.benchmarkChooseHelp')}</p>
          </div>
          <Button type="submit">{ti('portfolio.intelligence.apply')}</Button>
        </form>
        <form action={updateBenchmarkPreference} className="flex flex-wrap items-end gap-2">
          <input name="benchmark" type="hidden" value={benchmarkSpec} />
          <div className="min-w-64 flex-1">
            <p className="mb-1 text-xs text-gray-400">{benchmarkLabel}</p>
            {savedBenchmark === benchmarkSpec ? <p className="text-xs text-teal-300">{ti('portfolio.intelligence.benchmarkSavedNote', { label: benchmarkLabel })}</p> : null}
          </div>
          <Button type="submit" variant="outline">{ti('portfolio.intelligence.benchmarkSave')}</Button>
        </form>
      </div>
      <details className="mt-4 rounded-xl border border-gray-800 bg-gray-900/40 p-4" open={parsedBenchmark?.id === 'custom'}>
        <summary className="min-h-11 cursor-pointer font-medium text-gray-200">{ti('portfolio.intelligence.benchmarkCustomTitle')}</summary>
        <p className="mt-1 text-sm text-gray-400">{ti('portfolio.intelligence.benchmarkCustomHelp')}</p>
        <form aria-label={ti('portfolio.intelligence.benchmarkCustomTitle')} className="mt-3 flex flex-wrap items-end gap-2" method="get">
          <input name="years" type="hidden" value={years} />
          {[1, 2, 3, 4, 5].map((n) => {
            const current = parsedBenchmark?.weights[n - 1];
            return (
              <div className="flex items-end gap-2" key={n}>
                <div>
                  <label className="mb-1 block text-xs text-gray-400" htmlFor={`benchmark-component-${n}`}>{ti('portfolio.intelligence.benchmarkCustomComponent', { n })}</label>
                  <select className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" defaultValue={current?.[0] ?? ''} id={`benchmark-component-${n}`} name={`bc${n}`}>
                    <option value="">{ti('portfolio.intelligence.benchmarkCustomNone')}</option>
                    {BENCHMARK_COMPONENTS.map((component) => (
                      <option key={component.symbol} value={component.symbol}>{benchmarkComponentLabel(component.symbol, component.label, ti)} · {component.currency}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-gray-400" htmlFor={`benchmark-weight-${n}`}>{ti('portfolio.intelligence.benchmarkCustomWeight', { n })}</label>
                  <Input className="min-h-11 w-20" defaultValue={current?.[1] ?? ''} id={`benchmark-weight-${n}`} inputMode="decimal" max="100" min="0" name={`bw${n}`} step="0.5" type="number" />
                </div>
              </div>
            );
          })}
          <Button type="submit">{ti('portfolio.intelligence.benchmarkCustomApply')}</Button>
        </form>
      </details>
      {benchmarkInvalid ? <p className="mt-3 flex items-start gap-2 text-sm text-gray-400"><AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" /><span>{ti('portfolio.intelligence.benchmarkInvalid')}</span></p> : null}
      {data.benchmark.status === 'calculated' && comparable ? (
        <PlainSummary>{ti('portfolio.intelligence.benchmarkPlain')}</PlainSummary>
      ) : null}
      <div className="mt-3 space-y-1 text-sm leading-6">
        {benchmarkComponents.length > 0 ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkComponents', { list: benchmarkComponents.map((component) => `${benchmarkComponentLabel(component.symbol, component.label, ti)} ${pct(component.weight)} · ${component.currency}`).join(', ') })}</p>
        ) : null}
        {benchmarkComponents.length > 1 ? <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkBlendMethod')}</p> : null}
        {hasPriceIndexComponent ? <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkPriceIndexNote')}</p> : null}
        {(data.benchmark.missing_components ?? []).length > 0 ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkMissingComponents', { list: (data.benchmark.missing_components ?? []).join(', ') })}</p>
        ) : null}
        {data.benchmark.status === 'calculated' && !portfolioInBase ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkPortfolioUnverified', { baseCurrency: benchmarkCtx.baseCurrency ?? na })}</p>
        ) : null}
        {/* Sin benchmark o sin suficiente solape no hay comparación que
            pueda presentarse como una conversión fallida. */}
        {data.benchmark.status !== 'calculated' ? null : benchmarkConverted && benchmarkCtx.currencyRelation === 'different' ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkCurrencyConverted', { currencies: benchmarkCtx.benchmarkCurrencies.join(', '), baseCurrency: benchmarkCtx.baseCurrency ?? na })}</p>
        ) : benchmarkCtx.currencyRelation === 'different' && benchmarkCtx.benchmarkCurrencies.length > 1 ? (
          <p className="flex items-start gap-2 text-gray-400"><AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" /><span>{ti('portfolio.intelligence.benchmarkCurrencyMixed', { currencies: benchmarkCtx.benchmarkCurrencies.join(', '), baseCurrency: benchmarkCtx.baseCurrency ?? na })}</span></p>
        ) : benchmarkCtx.currencyRelation === 'different' ? (
          <p className="flex items-start gap-2 text-gray-400"><AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" /><span>{ti('portfolio.intelligence.benchmarkCurrencyDifferent', { baseCurrency: benchmarkCtx.baseCurrency ?? na, symbol: benchmarkCtx.symbol, benchmarkCurrency: benchmarkCtx.benchmarkCurrency ?? na })}</span></p>
        ) : benchmarkCtx.currencyRelation === 'same' ? (
          comparable ? <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkCurrencySame', { currency: benchmarkCtx.baseCurrency ?? na })}</p> : null
        ) : (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkCurrencyUnknown', { symbol: benchmarkCtx.symbol })}</p>
        )}
        {data.benchmark.status === 'calculated' && portfolioInBase && !benchmarkConverted && benchmarkCtx.currencyRelation === 'different' ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkNext')}</p>
        ) : null}
        {benchmarkCtx.horizon === null ? (
          <p className="text-gray-400">{ti('portfolio.intelligence.benchmarkProfileUnknown')}{' '}<Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/settings/perfil">{ti('portfolio.intelligence.benchmarkProfileLink')}</Link></p>
        ) : (
          <p className="text-gray-400">{ti(benchmarkCtx.horizonFit === 'short' ? 'portfolio.intelligence.benchmarkProfileShort' : 'portfolio.intelligence.benchmarkProfileLong', { horizon: ti(HORIZON_LABEL_KEYS[benchmarkCtx.horizon]) })}</p>
        )}
      </div>{data.benchmark.status === 'calculated' ? (() => {
        // Comparativa solo en la misma divisa: nativa igual a la base o
        // convertida a la base por el backend fecha a fecha. Sin
        // conversión, alpha/error de seguimiento/ratio se pintan N/D con
        // el motivo visible y los anualizados se etiquetan cada uno con
        // SU divisa; convertidos, el de la referencia va en divisa base.
        const notComparable = ti('portfolio.intelligence.benchmarkNotComparableShort');
        const cards: Array<[string, string, string | null]> = [
          [`${ti('portfolio.intelligence.benchmarkPortfolioAnnualized')} (${portfolioCurrency ?? ti('portfolio.intelligence.benchmarkCurrencyUnverified')})`, pct(data.benchmark.portfolio_annualized), null],
          [`${ti('portfolio.intelligence.benchmarkSymbolAnnualized', { symbol: data.benchmark.symbol })}${benchmarkConverted && benchmarkCtx.baseCurrency ? ` (${benchmarkCtx.baseCurrency})` : benchmarkCtx.benchmarkCurrencies.length > 0 ? ` (${benchmarkCtx.benchmarkCurrencies.join(', ')})` : ''}`, pct(data.benchmark.benchmark_annualized), null],
          [ti('portfolio.intelligence.benchmarkAlpha'), comparable ? pct(data.benchmark.alpha_annualized) : na, comparable ? null : notComparable],
          [ti('portfolio.intelligence.benchmarkTrackingError'), comparable ? pct(data.benchmark.tracking_error) : na, comparable ? null : notComparable],
          [ti('portfolio.intelligence.benchmarkInformationRatio'), comparable ? ratio(data.benchmark.information_ratio) : na, comparable ? null : notComparable],
          [ti('portfolio.intelligence.benchmarkObservations'), String(data.benchmark.observations), null],
        ];
        return (
          <section className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {cards.map(([label, value, reason]) => (
              <div className="rounded-xl border border-gray-800 bg-gray-900/40 p-4" key={label}>
                <div className="text-xs font-semibold uppercase text-gray-500">{label}</div>
                <div className="mt-2 text-xl font-semibold text-gray-100">{value}</div>
                {reason ? <div className="mt-1 text-xs leading-5 text-gray-400">{reason}</div> : null}
              </div>
            ))}
          </section>
        );
      })() : <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.benchmarkRequirement', { symbol: data.benchmark.symbol })}</p>}</section>
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5"><div className="flex flex-col gap-2 md:flex-row md:items-center"><h2 className="flex items-center gap-1 font-semibold text-gray-100">{ti('portfolio.intelligence.contributionTitle')}<InfoTip label={ti('portfolio.intelligence.contributionTitle')}><p>{ti('portfolio.intelligence.contributionNoteStart')}{data.ledger_contribution.base_currency ? ti('portfolio.intelligence.contributionNoteCurrency', { currency: data.ledger_contribution.base_currency }) : ''}{ti('portfolio.intelligence.contributionNoteEnd')}</p></InfoTip></h2><Badge className="md:ml-auto" variant="outline">{data.ledger_contribution.coverage.positions === 0 ? ti('portfolio.intelligence.contributionBadgeNone') : ti('portfolio.intelligence.contributionBadgeSome', { withContribution: data.ledger_contribution.coverage.with_contribution, positions: data.ledger_contribution.coverage.positions })}</Badge></div>{missingReasonCounts(contribution.rows, 'unknown').length > 0 ? <p className="mt-3 text-xs text-gray-400/90" data-testid="contribution-missing-summary">{ti('portfolio.intelligence.contributionMissingSummary', { reasons: missingReasonCounts(contribution.rows, 'unknown').map((entry) => `${ledgerReasonLabel(ti, entry.reason)} (${entry.count})`).join(', ') })}{isPartialContribution(data.ledger_contribution.coverage) ? ti('portfolio.intelligence.contributionPartialShareNote') : ''}</p> : null}<div aria-label={ti('portfolio.intelligence.contributionAria')} className="scroll-affordance-x mt-4 overflow-x-auto [contain:layout_paint]" role="region" tabIndex={0}><table className="w-full min-w-0 text-left text-sm [&_th]:px-2 [&_td]:px-2"><caption className="sr-only">{ti('portfolio.intelligence.contributionCaption')}</caption><thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.colTicker')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colStartValue')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colEndValue')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colNetInvested')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colIncome')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colPnl')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colWeight')}</th></tr></thead><tbody>{contribution.rows.map((row) => <tr className="border-b border-gray-900" key={row.ticker}><th className="py-3 text-left text-sm font-semibold text-teal-300" scope="row">{row.ticker}</th><td className="py-3 text-right">{f.formatNumber(row.start_value, { maximumFractionDigits: 0 })}</td><td className="py-3 text-right">{f.formatNumber(row.end_value, { maximumFractionDigits: 0 })}</td><td className="py-3 text-right">{f.formatNumber(row.net_invested, { maximumFractionDigits: 0 })}</td><td className="py-3 text-right">{f.formatNumber(row.income, { maximumFractionDigits: 0 })}</td><td className="py-3 text-right">{row.contribution_pnl === null ? <span title={ledgerReasonLabel(ti, row.reason ?? '')}>{na}<span className="sr-only"> ({ledgerReasonLabel(ti, row.reason ?? '')})</span></span> : f.formatNumber(row.contribution_pnl, { maximumFractionDigits: 0 })}</td><td className="py-3 text-right">{contributionShareToShow(row.contribution_share, data.ledger_contribution.coverage) === null && isPartialContribution(data.ledger_contribution.coverage) ? <span title={ti('portfolio.intelligence.shareNdPartialTitle', { withContribution: data.ledger_contribution.coverage.with_contribution, positions: data.ledger_contribution.coverage.positions })}>{na}</span> : pct(contributionShareToShow(row.contribution_share, data.ledger_contribution.coverage))}</td></tr>)}</tbody></table></div>{contribution.capped ? <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.contributionCapNote', { shown: contribution.rows.length, total: contribution.total })}{' '}<Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href={`${baseHref}${attributionExpanded}&contribucion=todas`}>{ti('portfolio.intelligence.showAllPositions', { total: contribution.total })}</Link></p> : null}{!contribution.capped && contributionExpanded && contribution.total > PORTFOLIO_ROWS_CAP ? <p className="mt-3 text-sm text-gray-400"><Link className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200" href={`${baseHref}${attributionExpanded}`}>{ti('portfolio.intelligence.showTopPositions', { cap: PORTFOLIO_ROWS_CAP })}</Link></p> : null}{data.ledger_contribution.total_pnl !== null ? <p className="mt-3 text-sm text-gray-400">{data.ledger_contribution.coverage.with_contribution < data.ledger_contribution.coverage.positions ? ti('portfolio.intelligence.totalPnlPartial', { withContribution: data.ledger_contribution.coverage.with_contribution, positions: data.ledger_contribution.coverage.positions }) : ti('portfolio.intelligence.totalPnlFull')}: <span className="font-semibold text-gray-100">{f.formatNumber(data.ledger_contribution.total_pnl, { maximumFractionDigits: 0 })} {data.ledger_contribution.base_currency}</span></p> : <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.totalPnlNoData')}</p>}</section>
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
      <div className="flex flex-col gap-2 md:flex-row md:items-center">
        <h2 className="flex items-center gap-1 font-semibold text-gray-100">
          {ti('portfolio.intelligence.accountingTitle')}
          <InfoTip label={ti('portfolio.intelligence.accountingTitle')}>
            <p>{ti('portfolio.intelligence.accountingNote', { currency: data.accounting_attribution.base_currency, start: f.formatMarketDate(data.accounting_attribution.period_start), end: f.formatMarketDate(data.accounting_attribution.period_end) })}</p>
          </InfoTip>
        </h2>
        <Badge className="md:ml-auto" variant="outline">{ti('portfolio.intelligence.accountingBadge')}</Badge>
      </div>
      <p className="mt-2 text-sm text-gray-400">{ti('portfolio.intelligence.accountingCoverage', { withTotal: data.accounting_attribution.coverage.with_total, positions: data.accounting_attribution.coverage.positions })}</p>
      {data.accounting_attribution.incomplete_components.length > 0 ? (
        <p className="mt-2 text-sm text-gray-400/90">
          {ti('portfolio.intelligence.accountingIncomplete', {
            components: ACCOUNTING_COMPONENT_KEYS.filter(([key]) => data.accounting_attribution.incomplete_components.includes(key)).map(([, labelKey]) => ti(labelKey)).join(', '),
            reasons: Object.entries(data.accounting_attribution.coverage.reasons).map(([reason, count]) => `${accountingReasonLabel(ti, reason)} (${count})`).join(', ') || accountingReasonLabel(ti, ''),
          })}
        </p>
      ) : null}
      <div aria-label={ti('portfolio.intelligence.accountingTitle')} className="mt-4 overflow-x-visible [contain:layout_paint]" role="region" tabIndex={0}>
        <table className="w-full min-w-0 text-left text-sm">
          <caption className="sr-only">{ti('portfolio.intelligence.accountingTitle')}</caption>
          <thead className="text-xs uppercase text-gray-500">
            <tr>
              <th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.accountingColComponent')}</th>
              <th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.accountingColAmount')} ({data.accounting_attribution.base_currency})</th>
            </tr>
          </thead>
          <tbody>
            {ACCOUNTING_COMPONENT_KEYS.map(([key, labelKey]) => (
              <tr className="border-b border-gray-900" key={key}>
                <th className="py-3 text-left font-normal text-gray-300" scope="row">{ti(labelKey)}</th>
                <td className="py-3 text-right text-gray-100">{data.accounting_attribution.components[key] === null || data.accounting_attribution.components[key] === undefined ? na : f.formatNumber(data.accounting_attribution.components[key], { maximumFractionDigits: 0 })}</td>
              </tr>
            ))}
            <tr className="border-b border-gray-800">
              <th className="py-3 text-left font-semibold text-gray-100" scope="row">{ti('portfolio.intelligence.accountingTotal')}</th>
              <td className="py-3 text-right font-semibold text-gray-100">{data.accounting_attribution.total_pnl === null ? na : f.formatNumber(data.accounting_attribution.total_pnl, { maximumFractionDigits: 0 })}</td>
            </tr>
            <tr>
              <th className="py-3 text-left font-normal text-gray-400" scope="row">{ti('portfolio.intelligence.accountingExternalFlow')}</th>
              <td className="py-3 text-right text-gray-400">{data.accounting_attribution.external_net_flow === null ? na : f.formatNumber(data.accounting_attribution.external_net_flow, { maximumFractionDigits: 0 })}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5"><div className="flex flex-col gap-2 md:flex-row md:items-center"><h2 className="flex items-center gap-1 font-semibold text-gray-100">{ti('portfolio.intelligence.attributionTitle')}<InfoTip label={ti('portfolio.intelligence.attributionTitle')}><p>{ti('portfolio.intelligence.attributionNoteStart')}{data.attribution.period_start && data.attribution.period_end ? ti('portfolio.intelligence.attributionNotePeriod', { start: f.formatMarketDate(data.attribution.period_start), end: f.formatMarketDate(data.attribution.period_end) }) : ti('portfolio.intelligence.attributionNoteHorizon', { years: data.horizon_years })}{ti('portfolio.intelligence.attributionNoteEnd')}</p></InfoTip></h2><Badge className="md:ml-auto" variant="outline">{ti('portfolio.intelligence.attributionBadge')}</Badge></div><div aria-label={ti('portfolio.intelligence.attributionAria')} className="scroll-affordance-x mt-4 overflow-x-auto [contain:layout_paint]" role="region" tabIndex={0}><table className="w-full min-w-0 text-left text-sm [&_th]:px-2 [&_td]:px-2"><caption className="sr-only">{ti('portfolio.intelligence.attributionCaption')}</caption><thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.colTicker')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colWeightOnEquity')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colPriceReturn')}</th>{Object.keys(data.attribution.portfolio_components).map((key) => <th className="border-b border-gray-800 py-2 text-right" key={key} scope="col">{etiquetaComponenteAtribucion(key, f.locale)}</th>)}</tr></thead><tbody>{attributionRows.rows.map((row) => <tr className="border-b border-gray-900" key={row.ticker}><th className="py-3 text-left text-sm font-semibold text-teal-300" scope="row">{row.ticker}{row.partial_history && row.period_start ? <Badge className="ml-2" variant="outline" title={ti('portfolio.intelligence.partialHistoryTitle')}>{ti('portfolio.intelligence.partialHistoryText', { date: f.formatMarketDate(row.period_start) })}</Badge> : null}</th><td className="py-3 text-right">{pct(row.weight)}</td><td className="py-3 text-right" title={row.period_start && row.period_end ? `${f.formatMarketDate(row.period_start)} - ${f.formatMarketDate(row.period_end)}` : undefined}>{pct(row.total_return)}</td>{Object.keys(data.attribution.portfolio_components).map((key) => <td className="py-3 text-right text-gray-400" key={key}>{attributionCell(ti, f, row.components[key] ?? null, key)}</td>)}</tr>)}</tbody></table></div>{attributionRows.capped ? <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.attributionCapNote', { shown: attributionRows.rows.length, total: attributionRows.total })}{' '}<Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href={`${baseHref}${contributionExpanded}&atribucion=todas`}>{ti('portfolio.intelligence.showAllPositions', { total: attributionRows.total })}</Link></p> : null}{!attributionRows.capped && attributionExpanded && attributionRows.total > PORTFOLIO_ROWS_CAP ? <p className="mt-3 text-sm text-gray-400"><Link className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200" href={`${baseHref}${contributionExpanded}`}>{ti('portfolio.intelligence.showTopPositions', { cap: PORTFOLIO_ROWS_CAP })}</Link></p> : null}{data.attribution.excluded_partial_histories && data.attribution.excluded_partial_histories.length > 0 ? <p className="mt-3 text-xs text-gray-400/90">{ti('portfolio.intelligence.excludedNote', { tickers: data.attribution.excluded_partial_histories.join(', ') })}</p> : null}</section>
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold text-gray-100">{ti('portfolio.intelligence.correlationsTitle')}</h2>
        {matrixDate(data.as_of)}
      </div>
      <p className="mt-2 text-xs text-gray-400">{ti('portfolio.intelligence.correlationsNote', { min: data.risk.correlation_min_observations, na })}</p>
      <p className="mt-1 text-xs text-gray-400">{ti('portfolio.intelligence.correlationLegend')}</p>
      <CorrelationMatrix
        label={ti('portfolio.intelligence.correlationsAria')}
        caption={ti('portfolio.intelligence.correlationsCaption')}
        axis={ti('portfolio.intelligence.correlationsVariable')}
        tickers={tickers}
        ratio={ratio}
        na={na}
        cell={(left, right) => {
          const observations = data.risk.correlation_observations?.[left]?.[right] ?? 0;
          const min = data.risk.correlation_min_observations;
          const title = left === right ? undefined : observations < min
            ? ti('portfolio.intelligence.corrTitleInsufficient', { n: observations, min })
            : ti('portfolio.intelligence.corrTitleOk', { n: observations });
          return { value: data.risk.correlations[left]?.[right], title };
        }}
      />
      {allTickers.length > tickers.length ? (
        <p className="mt-3 text-xs text-gray-400">{ti('portfolio.intelligence.correlationsCapNote', { shown: tickers.length, total: allTickers.length })}</p>
      ) : null}
    </section>
    <Suspense fallback={<section className="rounded-xl border border-gray-800 bg-surface-1 p-5" aria-busy="true">
      <h2 className="text-xl font-semibold text-gray-100">{ti('portfolio.intelligence.rmTitle')}</h2>
      <div className="mt-4 h-20 animate-pulse rounded-lg bg-gray-800" />
    </section>}>
      <RiskMatrixSection result={riskResult} ti={ti} f={f} retryHref={retryHref} />
    </Suspense>
  </main>;
}

type RiskMatrixResult = { matrix: PortfolioRiskMatrix } | { error: unknown };

function RiskMatrixSection({ result, ti, f, retryHref }: {
  result: Promise<RiskMatrixResult>; ti: TFunction; f: Formatters; retryHref: string;
}) {
  const resolved = use(result);
  if ('error' in resolved) {
    if (!isBackendUnavailableError(resolved.error)) throw resolved.error;
    return <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
      <h2 className="text-xl font-semibold text-gray-100">{ti('portfolio.intelligence.rmTitle')}</h2>
      <p className="mt-2 text-sm text-gray-400">{ti('ui.system.unavailable', { feature: ti('portfolio.intelligence.rmTitle') })}</p>
      <a className="mt-3 inline-flex min-h-11 items-center text-teal-300 underline" href={retryHref}>{ti('common.actions.retry')}</a>
    </section>;
  }
  const riskMatrix = resolved.matrix;
  const na = ti('common.na');
  const pct = (value: number | null) => f.formatPercent(value, { digits: 1 });
  const ratio = (value: number | null) => f.formatNumber(value, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const rmCorrelation = riskMatrix.correlation;
  const rmShrunk = rmCorrelation?.source === 'shrunk_covariance';
  const rmMethod = rmShrunk ? ti('portfolio.intelligence.rmBadgeShrunk')
    : rmCorrelation?.source === 'pearson_pairwise_min_20' ? ti('portfolio.intelligence.rmBadgePairwise')
    : na;
  const rmLabel = rmShrunk ? ti('portfolio.intelligence.rmAria') : `${ti('portfolio.intelligence.rmTitle')} · ${rmMethod}`;
  // Cada respuesta lleva su propia fecha de corte. Nunca usar la de la otra matriz.
  const matrixDate = (date: string) => date ? (
    <time className="text-sm text-gray-400 tabular-nums" dateTime={date}>{f.formatMarketDate(date)}</time>
  ) : null;
  const rmWeight = new Map(riskMatrix.positions.map((row) => [row.ticker, row.weight]));
  const rmKept = rmCorrelation ? topWeightIndices(rmCorrelation.tickers.map((ticker) => rmWeight.get(ticker))) : [];
  const rmTickers = rmCorrelation ? rmKept.map((i) => rmCorrelation.tickers[i]) : [];
  const rmIncluded = riskMatrix.positions.filter((position) => position.included);
  const rmCorrSummary = rmCorrelation ? correlationSummary(rmCorrelation.tickers, rmCorrelation.matrix, rmCorrelation.tickers.map((ticker) => rmWeight.get(ticker))) : null;
  const rmExcluded = riskMatrix.positions.filter((position) => !position.included);
  return <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold text-gray-100">{ti('portfolio.intelligence.rmTitle')}</h2>
        {rmCorrelation ? <Badge variant="outline">{rmMethod}</Badge> : null}
        {matrixDate(riskMatrix.as_of)}
      </div>
      {riskMatrix.warnings.length > 0 ? (
        <div className="mt-3 space-y-2">
          {riskMatrix.warnings.map((warning) => (
            <p className="flex items-start gap-2 rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-sm text-gray-300" key={warning.code}>
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{(RM_WARNING_KEYS as readonly string[]).includes(warning.code) ? ti(RM_WARNING_LABEL_KEYS[warning.code as keyof typeof RM_WARNING_LABEL_KEYS], { min: riskMatrix.window.min_sessions }) : warning.message}</span>
            </p>
          ))}
        </div>
      ) : null}
      {rmShrunk && riskMatrix.estimator && riskMatrix.window.sessions_common > 0 ? (<>
        <p className="mt-2 text-xs text-gray-500">{ti('portfolio.intelligence.rmNote', { n: riskMatrix.window.sessions_common, min: riskMatrix.window.min_sessions, s: f.formatNumber(riskMatrix.estimator.shrinkage, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) })}</p>
        <p className="mt-1 text-xs text-gray-400">{ti('portfolio.intelligence.correlationLegend')}</p>
      </>) : null}
      {rmCorrelation && rmCorrelation.tickers.length > 0 ? (
        <CorrelationMatrix
          label={rmLabel}
          caption={rmShrunk ? ti('portfolio.intelligence.rmCaption') : rmLabel}
          axis={ti('portfolio.intelligence.rmVariable')}
          tickers={rmTickers}
          ratio={ratio}
          na={na}
          cell={(_left, _right, row, column) => ({ value: rmCorrelation.matrix[rmKept[row]]?.[rmKept[column]] })}
        />
      ) : null}
      {rmCorrelation && rmCorrelation.tickers.length > rmTickers.length ? (
        <p className="mt-3 text-xs text-gray-500">{ti('portfolio.intelligence.correlationsCapNote', { shown: rmTickers.length, total: rmCorrelation.tickers.length })}</p>
      ) : null}
      {rmCorrSummary && rmCorrSummary.pairs > 0 ? (
        <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.rmCorrWeightedAvg')}: <span className="font-semibold text-gray-100">{ratio(rmCorrSummary.weightedAverage)}</span>{rmCorrSummary.maxPair ? <>{' · '}{ti('portfolio.intelligence.rmCorrMaxPair', { pair: `${rmCorrSummary.maxPair.left}–${rmCorrSummary.maxPair.right}` })}: <span className="font-semibold text-gray-100">{ratio(rmCorrSummary.maxPair.value)}</span></> : null}</p>
      ) : null}
      {riskMatrix.portfolio ? (
        <>
          <h3 className="mt-6 text-sm font-semibold text-gray-200">{ti('portfolio.intelligence.rmContributionTitle')}</h3>
          <p className="mt-1 text-xs text-gray-500">{ti('portfolio.intelligence.rmContributionNote')}</p>
          <div aria-label={ti('portfolio.intelligence.rmContributionTitle')} className="scroll-affordance-x mt-4 overflow-x-auto [contain:layout_paint]" role="region" tabIndex={0}>
            <table className="w-full min-w-0 text-left text-sm [&_th]:px-2 [&_td]:px-2">
              <caption className="sr-only">{ti('portfolio.intelligence.rmContributionTitle')}</caption>
              <thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.colTicker')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.colWeight')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmColWeightIncluded')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmColVol')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmColContribution')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmColMarginal')}</th></tr></thead>
              <tbody>{rmIncluded.map((row) => (
                <tr className="border-b border-gray-900" key={row.ticker}>
                  <th className="py-3 text-left text-sm font-semibold text-teal-300" scope="row">{row.ticker}</th>
                  <td className="py-3 text-right">{pct(row.weight)}</td>
                  <td className="py-3 text-right">{pct(row.weight_included ?? null)}</td>
                  <td className="py-3 text-right">{pct(row.vol_annualized ?? null)}</td>
                  <td className="py-3 text-right">{pct(row.risk_contribution ?? null)}</td>
                  <td className="py-3 text-right">{ratio(row.marginal_contribution ?? null)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.rmPortfolioVol')}: <span className="font-semibold text-gray-100">{pct(riskMatrix.portfolio.vol_annualized)}</span></p>
          {rmExcluded.length > 0 ? (
            <p className="mt-2 rounded-lg border border-gray-800 bg-gray-900/40 p-3 text-sm text-gray-400">{ti('portfolio.intelligence.rmCoverageNote', { n: rmIncluded.length })}</p>
          ) : null}
          {riskMatrix.factor_risk ? (
            <>
              <h3 className="mt-6 text-sm font-semibold text-gray-200">{ti('portfolio.intelligence.rmFactorTitle')}</h3>
              <p className="mt-1 text-xs text-gray-500">{ti('portfolio.intelligence.rmFactorNote')}</p>
              <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.rmEffectiveBets')}: <span className="font-semibold text-gray-100">{ratio(riskMatrix.factor_risk.effective_bets)}</span>{' · '}{ti('portfolio.intelligence.rmDiversification')}: <span className="font-semibold text-gray-100">{ratio(riskMatrix.factor_risk.diversification_ratio)}</span>{' · '}{ti('portfolio.intelligence.rmVarParametric')}: <span className="font-semibold text-gray-100">{pct(riskMatrix.factor_risk.parametric_var.horizons['1d']?.var_99 ?? null)} / {pct(riskMatrix.factor_risk.parametric_var.horizons['1m']?.var_99 ?? null)}</span>{' · '}{ti('portfolio.intelligence.rmEsParametric')}: <span className="font-semibold text-gray-100">{pct(riskMatrix.factor_risk.parametric_var.horizons['1d']?.es_99 ?? null)} / {pct(riskMatrix.factor_risk.parametric_var.horizons['1m']?.es_99 ?? null)}</span></p>
              <div aria-label={ti('portfolio.intelligence.rmFactorTitle')} className="mt-4 overflow-x-visible [contain:layout_paint]" role="region" tabIndex={0}>
                <table className="w-full min-w-0 text-left text-sm">
                  <caption className="sr-only">{ti('portfolio.intelligence.rmFactorTitle')}</caption>
                  <thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.rmFactorCol')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmFactorShare')}</th></tr></thead>
                  <tbody>{riskMatrix.factor_risk.factors.map((factor) => (
                    <tr className="border-b border-gray-900" key={factor.factor}>
                      <th className="py-3 text-left text-sm font-semibold text-teal-300" scope="row">F{factor.factor}</th>
                      <td className="py-3 text-right">{pct(factor.portfolio_variance_share)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <div aria-label={ti('portfolio.intelligence.rmScenarioCol')} className="mt-4 overflow-x-visible [contain:layout_paint]" role="region" tabIndex={0}>
                <table className="w-full min-w-0 text-left text-sm">
                  <caption className="sr-only">{ti('portfolio.intelligence.rmScenarioCol')}</caption>
                  <thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2" scope="col">{ti('portfolio.intelligence.rmScenarioCol')}</th><th className="border-b border-gray-800 py-2 text-right" scope="col">{ti('portfolio.intelligence.rmScenarioImpact')}</th></tr></thead>
                  <tbody>{riskMatrix.factor_risk.stress_scenarios.map((scenario) => (
                    <tr className="border-b border-gray-900" key={scenario.code}>
                      <th className="py-3 text-left text-sm font-normal text-gray-300" scope="row">{scenario.label}</th>
                      <td className="py-3 text-right">
                        {pct(scenario.portfolio_return)}
                        {scenario.portfolio_return !== null && scenario.portfolio_return < -1 ? (
                          <span className="block text-xs font-normal text-gray-400">{ti('portfolio.intelligence.rmStressExceedsEquity')}</span>
                        ) : null}
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              {riskMatrix.factor_risk.stress_scenarios.some((scenario) => scenario.portfolio_return !== null && scenario.portfolio_return < -1) ? (
                <p className="mt-3 text-sm text-gray-400">{ti('portfolio.intelligence.rmStressBelowMinus100')}</p>
              ) : null}
            </>
          ) : null}
        </>
      ) : null}
      {rmExcluded.length > 0 ? (
        <div className="mt-4 border-t border-gray-800 pt-3 text-sm">
          <p className="mb-2 text-gray-300">{ti('portfolio.intelligence.rmExcludedTitle')}</p>
          <ul className="space-y-1">
            {rmExcluded.map((row) => (
              <li className="text-gray-400" key={row.ticker}>{ti('portfolio.intelligence.rmExcludedLine', { ticker: row.ticker, reason: rmReasonLabel(ti, row.excluded_reason ?? ''), n: row.sessions })}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>;
}
