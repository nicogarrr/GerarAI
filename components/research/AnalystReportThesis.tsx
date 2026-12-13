import { hasRows, safeLink, thesisParagraphs, type ThesisV2, type ThesisV2Table } from '@/lib/research/thesis-v2';
import type { TranslateFn } from '@/lib/i18n/translate';

// Marcador exacto de _unverified_figures en tesis v2; la etiqueta que se lee sale de t().
const UNVERIFIED_FIGURE = /\[cifra no verificada\]/g;

/**
 * Tesis v2 de nivel comité dentro del Informe (pedido de Nico, 8-nov-2026:
 * «que lleguemos a un nivel de tesis mucho mejor»). Pura: cifras y tablas ya
 * vienen calculadas por el código; aquí solo se maquetan como documento
 * imprimible (prosa larga a una columna, tablas que no se parten de página).
 */
export function AnalystReportThesis({ thesis, t }: { thesis: ThesisV2 | null; t: TranslateFn }) {
  if (!thesis) return null;
  const h = thesis.headline;
  const pendingFigure = '[' + t('research.condState.toVerify') + ']';
  const qualitative = thesis.probability_status === 'not_applicable';
  const returns: Array<[string, string | null]> = qualitative ? [] : [
    [t('research.informe.tesis.irr5'), h.tir5],
    [t('research.informe.tesis.irr10'), h.tir10],
    [t('research.informe.tesis.base10'), h.base_tir10],
  ];
  const facts: Array<[string, string | null]> = [
    [t('research.informe.tesis.price'), h.price],
    ...returns,
    [t('research.informe.tesis.coe'), h.cost_of_equity],
    [t('research.informe.tesis.multiple'), h.multiple],
    [t('research.informe.tesis.peers'), h.peers_median],
  ];
  return (
    <article className="print-document min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-6 print:break-before-page" data-testid="informe-tesis-v2" aria-labelledby="tesis-v2-title">
      <header className="border-b border-gray-800 pb-3">
        <p className="text-xs uppercase tracking-wide text-gray-500">{t('research.informe.tesis.kicker', { date: thesis.as_of ?? '' })}</p>
        <h2 id="tesis-v2-title" className="mt-1 text-xl font-semibold text-gray-100">{t('research.informe.tesis.title', { company: thesis.company, ticker: thesis.ticker })}</h2>
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4" data-testid="tesis-v2-headline">
          {facts.map(([label, value]) => (
            <div className="min-w-0" key={label}>
              <dt className="text-xs text-gray-500">{label}</dt>
              <dd className="font-semibold text-gray-100">{value ?? t('research.informe.na')}</dd>
            </div>
          ))}
        </dl>
        {qualitative ? (
          <p className="mt-2 text-xs text-gray-400">{t('research.informe.tesis.noWeights')} {thesis.valuation_reason}</p>
        ) : thesis.probability_status !== 'absent' && thesis.probability_reason ? (
          <p className="mt-2 text-xs text-gray-400">{t('research.informe.tesis.probabilities', { reason: thesis.probability_reason })}</p>
        ) : null}
        {thesis.stale ? <p className="mt-2 text-xs text-amber-300">{t('research.informe.tesis.stale')}</p> : null}
      </header>
      {thesis.sections.map((section) => (
        <section className="mt-5" key={section.key} aria-labelledby={`tesis-${section.key}`}>
          <h3 id={`tesis-${section.key}`} className="mb-2 border-b border-gray-800 pb-1 text-base font-semibold text-teal-300 print:break-after-avoid">{section.title}</h3>
          {thesisParagraphs(section.text).map((p, i) => (
            <p className="mb-3 text-[15px] leading-relaxed text-gray-200 print:text-justify print:text-[11pt]" key={i}>
              {p.replace(UNVERIFIED_FIGURE, pendingFigure)}
            </p>
          ))}
          {section.tables.filter(hasRows).map((table) => (
            <ThesisTable key={table.title} table={table} section={section.key} t={t} />
          ))}
        </section>
      ))}
      <footer className="mt-6 border-t border-gray-800 pt-3 text-xs text-gray-500">
        <p>{t('research.informe.tesis.footer')}</p>
        {thesis.warnings.length ? (
          <>
            <p className="mt-2 font-semibold text-gray-400">{t('research.informe.tesis.warnings')}</p>
            <ul className="ml-4 list-disc">{thesis.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
          </>
        ) : null}
        {thesis.sources.length ? (
          <p className="mt-2">{t('research.informe.tesis.sources', { list: thesis.sources.join(' · ') })}</p>
        ) : null}
      </footer>
    </article>
  );
}

function watchValue(cell: string, t: TranslateFn): string {
  switch (cell) {
    case 'sin consumo': return t('research.informe.tesis.noBurn');
    case 'saltado': return t('research.informe.tesis.triggered');
    case 'No evaluable': return t('research.thesisArguments.status.no_evaluable');
    case 'No aplica': return t('research.redFlags.statusNotApplicable');
    case 'Aportar evidencia': return t('research.thesisGenerate.addEvidence');
    case 'Pendiente: falta evidencia': return t('research.condState.noEvidence');
    case 'sin capex': return t('research.informe.tesis.missingCapex');
    case 'sin flujo de caja operativo': return t('research.informe.tesis.missingOcf');
    case 'N/D': return t('research.informe.na');
  }
  const months = /^(< )?(\d+(?:,\d+)?) meses$/.exec(cell);
  return months ? (months[1] ?? '') + t('research.informe.tesis.cashMonths', { n: months[2] }) : cell;
}

function ThesisTable({ table, section, t }: { table: ThesisV2Table; section: string; t: TranslateFn }) {
  const watch = section === 'que_vigilar' || section === 'valoracion';
  return (
    <div className="mb-4 overflow-x-auto break-inside-avoid" role="region" aria-label={table.title} tabIndex={0}>
      <table className="w-full text-right text-xs print:text-[9pt]">
        <caption className="mb-1 text-left text-xs font-semibold text-gray-400">{table.title}</caption>
        <thead className="text-gray-500">
          <tr>{table.head.map((c, i) => <th className={`py-1 pl-2 font-medium ${i === 0 ? 'text-left' : ''}`} key={`${c}-${i}`} scope="col">{c}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => {
            const href = safeLink(table.links?.[r]);
            return (
              <tr className="border-t border-gray-800" key={r}>
                {row.map((raw, i) => {
                  if (i === 0) return <th className="py-1 text-left font-normal text-gray-300" key={i} scope="row">{raw}</th>;
                  const cell = watch ? watchValue(raw, t) : raw;
                  const last = i === row.length - 1;
                  return (
                    <td className="whitespace-nowrap py-1 pl-2 text-gray-100" key={i}>
                      {last && href ? <a className="text-teal-300 underline" href={href} target="_blank" rel="noopener noreferrer">{cell || href}</a> : cell}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
