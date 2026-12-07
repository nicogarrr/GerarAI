import type { ResearchMoatRanking, ResearchMoatRankingEntry } from '@/lib/actions/research.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
/** Fallback español sin RequestScope (tests y render directo): el acceso es de main (lib/i18n/t). */
const esT: TiFn = t;

function EvaluatedRow({ entry, rank }: { entry: ResearchMoatRankingEntry; rank: number }) {
  return (
    <tr data-testid={`moat-ranking-evaluated-${entry.ticker}`}>
      <td>{rank}</td>
      <td>
        <a href={`/research/${encodeURIComponent(entry.ticker)}`}>{entry.ticker}</a>
        <span className="text-muted-foreground"> {entry.name}</span>
      </td>
      <td>{entry.aggregate}/100</td>
      <td>
        {entry.evaluated_categories}/{entry.assessed_categories}
      </td>
      <td>{entry.market_structure.label}</td>
      <td>{entry.score_versions.join(', ')}</td>
    </tr>
  );
}

export function MoatRankingTable({ ranking, ti = esT }: { ranking: ResearchMoatRanking; ti?: TiFn }) {
  return (
    <section aria-label={ti('research.moat.ranking.title')}>
      <p className="text-sm text-muted-foreground">{ti('research.moat.ranking.intro')}</p>
      <p className="text-xs text-muted-foreground">
        {ti('research.moat.ranking.method', { method: ranking.method })}
      </p>

      <h2>{ti('research.moat.ranking.evaluatedTitle')}</h2>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>{ti('research.moat.ranking.colCompany')}</th>
            <th>{ti('research.moat.ranking.colAggregate')}</th>
            <th>{ti('research.moat.ranking.colCategories')}</th>
            <th>{ti('research.moat.ranking.colStructure')}</th>
            <th>{ti('research.moat.ranking.colPolicy')}</th>
          </tr>
        </thead>
        <tbody>
          {ranking.evaluated.map((entry, index) => (
            <EvaluatedRow key={entry.ticker} entry={entry} rank={index + 1} />
          ))}
        </tbody>
      </table>

      <h2>{ti('research.moat.ranking.notEvaluableTitle')}</h2>
      <ul>
        {ranking.not_evaluable.map((entry) => (
          <li key={entry.ticker} data-testid={`moat-ranking-not-evaluable-${entry.ticker}`}>
            <a href={`/research/${encodeURIComponent(entry.ticker)}`}>{entry.ticker}</a>
            {' · '}
            <span>{ti('research.moat.ranking.notEvaluableCell')}</span>
            {entry.reason ? <span className="text-muted-foreground"> · {entry.reason}</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
