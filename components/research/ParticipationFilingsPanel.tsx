import { Panel } from '@/components/ui/panel';
import { naFor } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { participationNumber, participationSource, type ParticipationFiling, type ParticipationResponse } from '@/lib/research/schedule13dg';

const PREVIEW_ROWS = 5;

/**
 * Verificada = leída por completo y con declarante y alguna cifra. El resto
 * no se borra ni se disfraza: sale de la lista principal y queda agrupado
 * como «sin verificar», plegado, con su enlace a la fuente.
 */
function isVerified(filing: ParticipationFiling): boolean {
  return filing.status === 'parsed' && Boolean(filing.holder_name)
    && (filing.aggregate_shares !== null || filing.percent_of_class !== null);
}

function formLabel(form: string, t: ReturnType<typeof createTranslator>): string {
  if (/13D/i.test(form)) return t('research.participation.form13d');
  if (/13G/i.test(form)) return t('research.participation.form13g');
  return form;
}

function FilingRow({ filing, locale }: { filing: ParticipationFiling; locale: Locale }) {
  const t = createTranslator(locale);
  const na = naFor(locale);
  const source = participationSource(filing.source_url);
  return (
    <li className="rounded-lg border border-gray-800 p-3 text-sm">
      <p className="font-medium text-gray-200">{filing.holder_name || t('research.participation.holderUnknown')} · {formLabel(filing.form, t)}</p>
      <p className="mt-1 text-gray-300">{t('research.participation.shares', { shares: participationNumber(filing.aggregate_shares, false, locale), percent: participationNumber(filing.percent_of_class, true, locale) })}</p>
      <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-gray-400"><span>{t('research.participation.positionAt', { date: filing.snapshot_date || na })}</span><span>{t('research.participation.filedOn', { date: filing.filing_date || na })}</span></p>
      {filing.status !== 'parsed' ? <p className="mt-1 text-xs text-amber-300">{t('research.participation.pending')}</p> : null}
      <p className="mt-1 text-xs text-gray-500">{filing.accession_number}{source ? <> · <a className="inline-flex min-h-11 items-center text-teal-300 underline" href={source} rel="noopener noreferrer" target="_blank">{t('research.participation.secDocument')}</a></> : ` · ${t('research.participation.sourceUnknown')}`}</p>
    </li>
  );
}

/**
 * Grandes accionistas 13D/G con divulgación progresiva: una línea de resumen
 * (cuántas declaraciones y la mayor participación declarada), las 5 mayores
 * participaciones verificadas y el resto plegado. Antes se volcaban todas
 * las filas (~40 en ASTS), incluidas las N/D, como si fueran contenido.
 */
export function ParticipationFilingsPanel({ data, locale = 'es' }: { data: ParticipationResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  const na = naFor(locale);
  if (data === null) {
    return <Panel title={t('research.participation.title')}><p className="text-sm text-gray-400" role="status">{t('research.participation.loadError')}</p></Panel>;
  }
  if (data.filings.length === 0) {
    return <Panel title={t('research.participation.title')}><p className="text-sm text-gray-400" role="status">{t('research.participation.empty')}</p></Panel>;
  }
  const verified = data.filings.filter(isVerified).sort((a, b) =>
    (b.percent_of_class ?? -1) - (a.percent_of_class ?? -1)
    || (b.filing_date ?? '').localeCompare(a.filing_date ?? ''));
  const unverified = data.filings.filter((filing) => !isVerified(filing));
  const preview = verified.slice(0, PREVIEW_ROWS);
  const rest = verified.slice(PREVIEW_ROWS);
  const largest = verified[0];
  return (
    <Panel title={t('research.participation.title')}>
      <p className="text-sm text-gray-200">
        {largest
          ? t('research.participation.summary', {
              count: data.filings.length,
              holder: largest.holder_name ?? t('research.participation.holderUnknown'),
              percent: participationNumber(largest.percent_of_class, true, locale),
              date: largest.snapshot_date || na,
            })
          : t('research.participation.summaryUnverified', { count: data.filings.length })}
      </p>
      <p className="mb-3 mt-1 text-sm text-gray-400">{t('research.participation.intro')}</p>
      {preview.length ? (
        <ul className="space-y-3">{preview.map((filing) => <FilingRow filing={filing} key={filing.accession_number} locale={locale} />)}</ul>
      ) : null}
      {rest.length ? (
        <details className="mt-3">
          <summary className="flex min-h-11 cursor-pointer items-center text-sm text-teal-300">{t('research.participation.showAll', { count: verified.length })}</summary>
          <ul className="mt-2 space-y-3">{rest.map((filing) => <FilingRow filing={filing} key={filing.accession_number} locale={locale} />)}</ul>
        </details>
      ) : null}
      {unverified.length ? (
        <details className="mt-3">
          <summary className="flex min-h-11 cursor-pointer items-center text-sm text-gray-400">{t('research.participation.unverifiedGroup', { count: unverified.length })}</summary>
          <ul className="mt-2 space-y-3">{unverified.map((filing) => <FilingRow filing={filing} key={filing.accession_number} locale={locale} />)}</ul>
        </details>
      ) : null}
    </Panel>
  );
}
