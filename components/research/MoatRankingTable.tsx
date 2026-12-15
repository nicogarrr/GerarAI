import type { ResearchMoatRanking, ResearchMoatRankingEntry } from '@/lib/actions/research.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { MoatRankingColumns } from './MoatRankingColumns';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
/** Fallback español sin RequestScope (tests y render directo): el acceso es de main (lib/i18n/t). */
const esT: TiFn = t;

function EvaluatedRow({ entry, rank }: { entry: ResearchMoatRankingEntry; rank: number }) {
  return (
    <tr className="border-b border-gray-900" data-testid={`moat-ranking-evaluated-${entry.ticker}`}>
      <td className="py-3 pr-2">{rank}</td>
      <td className="py-3 px-2">
        <a className="inline-flex min-h-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(entry.ticker)}`}>{entry.ticker}</a>
        <span className="block text-muted-foreground sm:inline"> {entry.name}</span>
      </td>
      <td className="py-3 px-2 text-right">{entry.aggregate}/100</td>
      <td className="py-3 px-2 text-right group-data-[hide-moat-evidence]/moat:hidden" data-moat-col="evidence">
        {entry.evaluated_categories}/{entry.assessed_categories}
      </td>
      <td className="py-3 px-2 group-data-[hide-moat-structure]/moat:hidden" data-moat-col="structure">{entry.market_structure.label}</td>
      <td className="py-3 pl-1 md:pl-2 max-md:text-[11px] max-md:[overflow-wrap:anywhere] group-data-[hide-moat-policy]/moat:hidden max-md:group-data-[moat-policy-default]/moat:hidden" data-moat-col="policy">{entry.score_versions.join(', ')}</td>
    </tr>
  );
}

export function MoatRankingTable({ ranking, ti = esT }: { ranking: ResearchMoatRanking; ti?: TiFn }) {
  // MOAT_RANKING_V1 es el nombre interno del método; en la interfaz se
  // muestra su etiqueta legible (otra PR arregla esta tabla, hallazgo 18
  // de la auditoría 7: aquí solo el cambio de etiqueta mínimo).
  const methodLabel = ranking.method === 'MOAT_RANKING_V1'
    ? ti('research.moat.ranking.methodV1')
    : ranking.method;
  return (
    <section aria-label={ti('research.moat.ranking.title')}>
      <p className="text-sm text-muted-foreground">{ti('research.moat.ranking.intro')}</p>
      <p className="text-xs text-muted-foreground">
        {ti('research.moat.ranking.method', { method: methodLabel })}
      </p>

      {/* Sin empresas con foso evaluado no se pinta la sección: antes se
        renderizaba la tabla «Con foso evaluado» vacía y sin mensaje
        (auditoría 7). La intro ya explica el reparto — solo se ordenan las
        evaluadas y el resto aparece aparte sin nota — así que la tabla vacía
        no aportaba nada; tampoco hace falta una clave i18n nueva para decir
        lo mismo. */}
      {ranking.evaluated.length > 0 ? (
        <>
          <h2 className="mt-4 text-base font-semibold text-gray-100">{ti('research.moat.ranking.evaluatedTitle')}</h2>
          <MoatRankingColumns labels={{
            button: ti('ui.colToggle.button'),
            reset: ti('ui.colToggle.reset'),
            evidence: ti('research.moat.ranking.colCategories'),
            structure: ti('research.moat.ranking.colStructure'),
            policy: ti('research.moat.ranking.colPolicy'),
          }}>
            <div className="scroll-affordance-x overflow-x-auto" role="region" tabIndex={0} aria-label={ti('research.moat.ranking.evaluatedTitle')}>
              <table className="w-full text-left text-xs sm:text-sm">
                <thead className="text-xs uppercase text-gray-500">
                  <tr>
                    <th className="border-b border-gray-800 py-2 pr-2" scope="col">#</th>
                    <th className="border-b border-gray-800 px-2 py-2" scope="col">{ti('research.moat.ranking.colCompany')}</th>
                    <th className="border-b border-gray-800 px-2 py-2 text-right" scope="col">{ti('research.moat.ranking.colAggregate')}</th>
                    <th className="border-b border-gray-800 px-2 py-2 text-right group-data-[hide-moat-evidence]/moat:hidden" scope="col" data-moat-col="evidence">{ti('research.moat.ranking.colCategories')}</th>
                    <th className="border-b border-gray-800 px-2 py-2 group-data-[hide-moat-structure]/moat:hidden" scope="col" data-moat-col="structure">{ti('research.moat.ranking.colStructure')}</th>
                    <th className="border-b border-gray-800 py-2 pl-1 md:pl-2 max-md:text-[10px] max-md:whitespace-nowrap group-data-[hide-moat-policy]/moat:hidden max-md:group-data-[moat-policy-default]/moat:hidden" scope="col" data-moat-col="policy">{ti('research.moat.ranking.colPolicy')}</th>
                  </tr>
                </thead>
                <tbody>
                  {ranking.evaluated.map((entry, index) => (
                    <EvaluatedRow key={entry.ticker} entry={entry} rank={index + 1} />
                  ))}
                </tbody>
              </table>
            </div>
          </MoatRankingColumns>
        </>
      ) : null}

      <h2 className="mt-6 text-base font-semibold text-gray-100">{ti('research.moat.ranking.notEvaluableTitle')}</h2>
      {/* Sin colapsar, la lista de no evaluables (pueden ser cientos) enterraba
          el ranking y hacía la página interminable en móvil. */}
      <details>
        <summary className="flex min-h-11 cursor-pointer items-center text-sm text-teal-300">
          {ti('research.moat.ranking.notEvaluableShow', { count: ranking.not_evaluable.length })}
        </summary>
      <ul>
        {ranking.not_evaluable.map((entry) => (
          <li key={entry.ticker} data-testid={`moat-ranking-not-evaluable-${entry.ticker}`}>
            <a className="inline-flex min-h-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(entry.ticker)}`}>{entry.ticker}</a>
            {' · '}
            <span>{ti('research.moat.ranking.notEvaluableCell')}</span>
            {entry.reason ? <span className="text-muted-foreground"> · {entry.reason}</span> : null}
          </li>
        ))}
      </ul>
      </details>
    </section>
  );
}
