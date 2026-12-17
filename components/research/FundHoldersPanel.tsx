import { formatMarketCapUsd, formatMarketDate, naFor } from '@/lib/format';
import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import { DEFAULT_LOCALE, intlLocale, parseLocale, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { datasetLabel, fundHoldersExtraNotices, fundHoldersNotice, type FundHolder, type FundHolders } from '@/lib/research/fund-holders';
import { compactShares, pct } from '@/lib/research/institutional-holders';
import { overlapText } from '@/lib/ownership/overlap-text';

function usd(value: number | null, intl: string): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return naFor(parseLocale(intl));
  // Escala compacta única de la app («4,87 mil M US$»), no el compacto de
  // Intl en es-ES («4870 M US$») ni el inglés («$4.9B») sin espacio.
  return formatMarketCapUsd(value, undefined, parseLocale(intl));
}

function Row({ fund, intl, t, mode }: { fund: FundHolder; intl: string; t: ReturnType<typeof createTranslator>; mode: 'shares' | 'weight' }) {
  const weight = pct(fund.weight_pct, intl);
  const na = naFor(parseLocale(intl));
  const href = safeHttpsUrl(fund.filing_url);
  const shares = typeof fund.shares === 'number' && Number.isFinite(fund.shares)
    ? compactShares(fund.shares, intl)
    : na;
  return (
    <li className="flex flex-col gap-1 border-b border-gray-800/70 py-2 last:border-0">
      <div className="flex items-baseline justify-between gap-3">
        {href ? (
          <a className="flex min-h-11 min-w-0 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href={href} rel="noopener noreferrer" target="_blank">{/* break-words: truncate cortaba nombres de fondos (medido en prod a 375px, 3-dic-2026:
              «VANGUARD TOTAL STOCK MARKET INDEX FUND» perdía ~95px sin forma de leerlo entero en móvil). */}
          <span className="break-words">{fund.name}</span></a>
        ) : (
          <span className="min-w-0 break-words text-sm font-medium text-gray-100">{fund.name}</span>
        )}
        <span className="shrink-0 text-sm tabular-nums text-gray-100">
          {mode === 'shares' ? shares : (weight ?? na)}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-500">
        {mode === 'shares' ? (
          <span>{t('research.fondos.weightOfFund', { pct: weight ?? na })}</span>
        ) : (
          <span>{t('research.fondos.sharesValue', { shares: shares, value: usd(fund.value_usd, intl) })}</span>
        )}
        <span>{t('research.fondos.portfolioAt', { date: formatMarketDate(fund.report_date, undefined, undefined, parseLocale(intl)) })}</span>
        {fund.net_assets_usd !== null ? <span>{t('research.fondos.netAssets', { value: usd(fund.net_assets_usd, intl) })}</span> : null}
      </div>
    </li>
  );
}

/**
 * Fondos y ETF de EE. UU. que tienen la acción (SEC Form N-PORT): los de más
 * acciones (volumen pasivo) y aquellos donde más pesa (apuestas temáticas).
 * Cada nombre enlaza a su N-PORT en EDGAR; el pie cita el fichero de la SEC.
 */
export function FundHoldersPanel({ data, locale = DEFAULT_LOCALE }: { data: FundHolders | null; locale?: Locale }) {
  const t = createTranslator(locale);
  const intl = intlLocale(locale);
  const na = naFor(locale);
  const sourceHref = safeHttpsUrl(data?.source?.page);
  const title = <h3 className="text-base font-semibold text-gray-100">{t('research.fondos.title')}</h3>;
  if (!data || data.status !== 'ok' || !data.totals) {
    const message = !data
      ? t('research.fondos.loadError')
      : data.status === 'sin_identificador'
        ? (overlapText(data.identity_source, locale) ?? t('research.fondos.noCusip'))
        : data.status === 'sin_snapshot_vinculado'
          ? t('research.fondos.noLinkedSnapshot')
          : t('research.fondos.empty');
    return (
      <section aria-label={t('research.fondos.title')} className="space-y-2 rounded-lg border border-gray-800 p-4" data-testid="fondos">
        {title}
        <p className="text-sm text-gray-400" role="status">{message}</p>
      </section>
    );
  }
  if (data.totals.funds === 0) {
    // Cero OBSERVADO: el fichero se procesó y la acción no está en él. No es
    // «0 fondos declaran 0 acciones»: se dice que no aparece en este fichero.
    return (
      <section aria-label={t('research.fondos.title')} className="space-y-2 rounded-lg border border-gray-800 p-4" data-testid="fondos">
        {title}
        <p className="text-sm text-gray-400" role="status">{t('research.fondos.notInDataset', { dataset: datasetLabel(data.dataset, intl) })}</p>
      </section>
    );
  }
  return (
    <section aria-label={t('research.fondos.title')} className="space-y-4 rounded-lg border border-gray-800 p-4" data-testid="fondos">
      <header className="space-y-1">
        {title}
        <p className="text-sm text-gray-300">
          {t(data.totals.funds === 1 ? 'research.fondos.summaryOne' : 'research.fondos.summary', {
            funds: new Intl.NumberFormat(intl).format(data.totals.funds),
            shares: typeof data.totals.shares === 'number' && Number.isFinite(data.totals.shares)
              ? compactShares(data.totals.shares, intl)
              : na,
            value: usd(data.totals.value_usd, intl),
            dataset: datasetLabel(data.dataset, intl),
          })}
        </p>
        <p className="text-xs text-gray-400" data-testid="fondos-valuation">
          {t('research.fondos.filedValuation', { value: na })}{' '}
          {data.dataset ? t('research.fondos.datasetDateBasis', { dataset: datasetLabel(data.dataset, intl) }) : null}
        </p>
      </header>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="min-w-0">
          <h4 className="text-sm font-medium text-gray-300">{t('research.fondos.top')}</h4>
          <ol className="mt-1">{data.top_funds.map((f) => <Row fund={f} intl={intl} key={`s-${f.accession}`} mode="shares" t={t} />)}</ol>
        </div>
        <div className="min-w-0">
          <h4 className="text-sm font-medium text-gray-300">{t('research.fondos.byWeight')}</h4>
          {data.by_weight.length ? (
            <ol className="mt-1">{data.by_weight.map((f) => <Row fund={f} intl={intl} key={`w-${f.accession}`} mode="weight" t={t} />)}</ol>
          ) : <p className="mt-1 text-sm text-gray-400">{t('research.fondos.noWeight')}</p>}
        </div>
      </div>
      {fundHoldersExtraNotices(data.limitations).length > 0 ? (
        <ul className="space-y-1" role="status">
          {fundHoldersExtraNotices(data.limitations).map((notice) => (
            <li className="text-xs text-gray-400" key={notice}>{fundHoldersNotice(notice, locale)}</li>
          ))}
        </ul>
      ) : null}
      <p className="text-xs text-gray-500">
        {t('research.fondos.source')}{' '}
        {sourceHref ? (
          <a className="relative flex min-h-11 w-fit items-center text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href={sourceHref} rel="noopener noreferrer" target="_blank">SEC Form N-PORT Data Sets</a>
        ) : 'SEC Form N-PORT Data Sets'}
        {' · '}{t('research.fondos.limits')}
      </p>
    </section>
  );
}
