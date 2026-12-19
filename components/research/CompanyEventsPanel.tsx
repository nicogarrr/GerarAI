import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { Panel } from '@/components/ui/panel';
import { naFor } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { eventFilings, eventFilingUrl, filingLabel, knownHour, materialKind, meetingFilings, splitRatioLabel, type CompanyEventsHub } from '@/lib/research/company-events';
import { sourceDisplay } from '@/lib/research/source-display';

const num = (v: number | null | undefined, locale: Locale, digits = 2): string | null =>
  typeof v === 'number' && Number.isFinite(v) ? new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(v) : null;

/**
 * Eventos de la empresa: próxima fecha de resultados, últimos trimestres y filings de evento
 * (8-K, 6-K, DEF 14A, 10-K/10-Q) con enlace a la SEC. Todo con su fuente; la ausencia es un
 * estado dicho, nunca un cero ni una fecha supuesta.
 * Sin título propio: la ficha ya pinta «Eventos y resultados» como h2 de la
 * sección (auditoría A10: el título salía dos veces en Datos y fuentes).
 */
export function CompanyEventsPanel({ data, locale = 'es', ticker, refreshSplitsAction }: {
  data: CompanyEventsHub;
  locale?: Locale;
  ticker?: string;
  /** Acción de servidor que ingiere splits; sin ella no se pinta el botón de refresco. */
  refreshSplitsAction?: (formData: FormData) => Promise<unknown>;
}) {
  const t = createTranslator(locale);
  const na = naFor(locale);
  const { events, filings, materials, splits } = data;
  const next = events?.next_event ?? null;
  const hour = knownHour(next?.hour ?? null);
  const list = eventFilings(filings);
  const meetings = meetingFilings(filings);
  return <Panel>
    <p className="mb-3 text-sm text-gray-400">{t('research.companyEvents.intro')}</p>
    <section className="mb-4" aria-label={t('research.companyEvents.nextTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.nextTitle')}</h3>
      {events === null || events.calendar_status === 'unavailable'
        ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.calendarUnavailable')}</p>
        : next?.date
          ? <p className="mt-1 text-sm text-gray-300">
              {next.date}{hour ? ` · ${hour === 'bmo' ? t('research.companyEvents.hourBmo') : t('research.companyEvents.hourAmc')}` : ''}
              {next.quarter && next.year ? ` · ${t('research.companyEvents.quarter', { quarter: next.quarter, year: next.year })}` : ''}
              {' · '}{t('research.companyEvents.estimates', { eps: num(next.eps_estimate, locale) ?? na })}
              <span className="ml-2 text-xs text-gray-500">{sourceDisplay(next.source, t)}</span>
            </p>
          : events.calendar_status === 'ok' ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.nextNone')}</p> : null}
      {events?.calendar_status === 'partial' ? <p className="mt-1 text-xs text-gray-400">{t('research.companyEvents.calendarPartial')}</p> : null}
    </section>
    <section className="mb-4" aria-label={t('research.companyEvents.historyTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.historyTitle')}</h3>
      {events === null || events.history.length === 0
        ? <p className="mt-1 text-sm text-gray-400">{events?.eps_history_status === 'unavailable' || events === null ? t('research.companyEvents.historyUnavailable') : events.eps_history_status === 'ok' && events.calendar_status === 'ok' ? t('research.companyEvents.historyNone') : t('research.companyEvents.historyPartial')}</p>
        : <ul className="mt-1 space-y-1 text-sm text-gray-300">{events.history.map((h) => <li key={`${h.period}-${h.year}-${h.quarter}-${h.source}`}>
            {h.release_date ? `${t('research.companyEvents.historyReleaseDate')}: ${h.release_date}` : null}
            {h.release_date && h.fiscal_period ? ' · ' : null}
            {h.fiscal_period ? `${t('research.companyEvents.historyFiscalPeriod')}: ${h.fiscal_period}` : null}
            {!h.release_date && !h.fiscal_period ? `${t('research.companyEvents.historyUnclassifiedDate')}: ${h.period}` : null}
            {' · '}{t('research.companyEvents.epsLine', { actual: num(h.eps_actual, locale) ?? na, estimate: num(h.eps_estimate, locale) ?? na })}
            {num(h.eps_surprise_percent, locale, 1) ? ` · ${t('research.companyEvents.surprise', { pct: num(h.eps_surprise_percent, locale, 1) ?? na })}` : ''}
            <span className="ml-2 text-xs text-gray-500">{sourceDisplay(h.source, t)}</span>
          </li>)}</ul>}
      {events?.eps_history_status === 'partial' && events.history.length > 0 ? <p className="mt-1 text-xs text-gray-400">{t('research.companyEvents.historyPartial')}</p> : null}
    </section>
    <section className="mb-4" aria-label={t('research.companyEvents.splitsTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.splitsTitle')}</h3>
      {splits == null
        ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.splitsUnavailable')}</p>
        : splits.count === 0
          ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.splitsNone', { ticker: splits.ticker })}</p>
          : <ul className="mt-1 space-y-1 text-sm text-gray-300">{splits.events.map((s) => <li key={s.id}>
              {splitRatioLabel(s.ratio, s.action_type) ?? na}{' · '}{s.effective_date ?? na}
              {s.action_type === 'reverse_split' ? ` · ${t('research.companyEvents.splitsReverse')}` : ''}
              <span className="ml-2 text-xs text-gray-500">{sourceDisplay(s.source, t)}</span>
            </li>)}</ul>}
      {splits != null ? <p className="mt-1 text-xs text-gray-500">{t('research.companyEvents.splitsNote')}</p> : null}
      {refreshSplitsAction && ticker ? <MutationForm aria-label={t('research.companyEvents.splitsRefreshFormAria')} action={refreshSplitsAction} successMessage={t('research.companyEvents.splitsRefreshed')}><Button type="submit" variant="outline" className="mt-2">{t('research.companyEvents.splitsRefresh')}</Button></MutationForm> : null}
    </section>
    <section className="mb-4" aria-label={t('research.companyEvents.materialsTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.materialsTitle')}</h3>
      {materials === null || materials.status === 'no_disponible'
        ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.materialsUnavailable')}</p>
        : materials.status === 'sin_cobertura_sec'
          ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.materialsNoCoverage')}</p>
          : materials.items.length === 0
            ? <p className="mt-1 text-sm text-gray-400">{materials.status === 'ok' ? t('research.companyEvents.materialsNone') : t('research.companyEvents.materialsUnavailable')}</p>
            : <ul className="mt-1 space-y-2 text-sm text-gray-300">{materials.items.map((item, index) => <li key={item.accession ?? `m-${index}`} data-testid="materials-row">
                <span className="font-medium">{item.filed_at ?? na}</span>
                {item.period_label ? ` · ${t('research.companyEvents.materialsPeriod', { label: item.period_label })}` : ''}
                {item.status === 'no_disponible' ? <span className="ml-2 text-gray-400">{t('research.companyEvents.materialsItemUnavailable')}</span> : null}
                {item.status === 'periodo_no_verificado' ? <span className="ml-2 text-gray-400">{t('research.companyEvents.materialsUnverified')}</span> : null}
                {item.partial ? <span className="ml-2 text-gray-400">{t('research.companyEvents.materialsPartial')}</span> : null}
                {item.documents.length > 0 ? <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1">{item.documents.map((doc, docIndex) => {
                  const href = eventFilingUrl(doc.url);
                  const kind = materialKind(doc.kind);
                  const label = kind === 'nota_prensa' ? t('research.companyEvents.materialPress') : kind === 'presentacion' ? t('research.companyEvents.materialDeck') : t('research.companyEvents.materialDoc');
                  return href ? <a key={`${doc.url}-${doc.exhibit}-${docIndex}`} className="inline-flex min-h-11 items-center text-teal-300 underline" href={href} target="_blank" rel="noopener noreferrer">{label} ({doc.exhibit})</a> : <span key={`${doc.url}-${doc.exhibit}-${docIndex}`} className="text-gray-500">{label} ({doc.exhibit}): {t('research.companyEvents.noLink')}</span>;
                })}</span> : null}
              </li>)}</ul>}
      {materials?.status === 'ok' ? <p className="mt-1 text-xs text-gray-500">{t('research.companyEvents.materialsCaveat')}</p> : null}
    </section>
    <section aria-label={t('research.companyEvents.filingsTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.filingsTitle')}</h3>
      {filings === null || filings.sec_status === 'unavailable' && list.length === 0
        ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.filingsUnavailable')}</p>
        : list.length === 0
          ? (filings.sec_status === 'ok' ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.filingsNone')}</p> : null)
          : <ul className="mt-1 space-y-1 text-sm text-gray-300">{list.map((f) => {
              const href = eventFilingUrl(f.url);
              return <li key={f.accession}>
                <span className="font-medium">{f.form}</span>{filingLabel(f) === 'proxy' ? ` · ${t('research.companyEvents.labelProxy')}` : filingLabel(f) === 'vote' ? ` · ${t('research.companyEvents.labelVote')}` : filingLabel(f) === 'results' ? ` · ${t('research.companyEvents.labelResults')}` : ''}{' · '}{f.filed_at ?? na}
                {f.period ? ` · ${t('research.companyEvents.period', { date: f.period })}` : ''}
                {' · '}{href ? <a className="inline-flex min-h-11 items-center text-teal-300 underline" href={href} target="_blank" rel="noopener noreferrer">{t('research.companyEvents.openSec')}</a> : <span className="text-gray-500">{t('research.companyEvents.noLink')}</span>}
              </li>;
            })}</ul>}
      {filings?.sec_status === 'partial' ? <p className="mt-1 text-xs text-gray-400">{t('research.companyEvents.filingsPartial')}</p> : null}
    </section>
    <section className="mt-4" aria-label={t('research.companyEvents.meetingsTitle')}>
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.meetingsTitle')}</h3>
      {filings === null || (filings.sec_status === 'unavailable' && meetings.length === 0)
        ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.filingsUnavailable')}</p>
        : meetings.length === 0
          ? (filings.sec_status === 'ok' ? <p className="mt-1 text-sm text-gray-400">{t('research.companyEvents.meetingsNone')}</p> : null)
          : <ul className="mt-1 space-y-1 text-sm text-gray-300">{meetings.map((f) => {
              const href = eventFilingUrl(f.url);
              return <li key={`m-${f.accession}`} data-testid="meeting-row">
                <span className="font-medium">{filingLabel(f) === 'proxy' ? t('research.companyEvents.labelProxyShort') : t('research.companyEvents.labelVoteShort')}</span>{' · '}{t('research.companyEvents.filedOn', { date: f.filed_at ?? na })}
                {' · '}{href ? <a className="inline-flex min-h-11 items-center text-teal-300 underline" href={href} target="_blank" rel="noopener noreferrer">{t('research.companyEvents.openSec')}</a> : <span className="text-gray-500">{t('research.companyEvents.noLink')}</span>}
              </li>;
            })}</ul>}
      {filings?.sec_status === 'partial' ? <p className="mt-1 text-xs text-gray-400">{t('research.companyEvents.filingsPartial')}</p> : null}
      <p className="mt-1 text-xs text-gray-500">{t('research.companyEvents.meetingsCaveat')}</p>
    </section>
    <p className="mt-3 text-xs text-gray-500">{t('research.companyEvents.footer')}</p>
  </Panel>;
}
