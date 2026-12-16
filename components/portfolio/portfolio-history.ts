import type { PortfolioHistoryKind } from '@/lib/actions/portfolio-history.actions';

/** Filtros del historial único, en el orden en que se pintan. */
export const HISTORY_KINDS: readonly PortfolioHistoryKind[] = [
    'all',
    'buy',
    'sell',
    'contribution',
    'withdrawal',
];

export const HISTORY_PAGE_SIZE = 50;

/**
 * Lee el filtro de la URL. Los enlaces viejos de Movimientos usaban
 * `type=buy|sell`; se aceptan como alias de `kind` para que un enlace
 * guardado siga aterrizando en el mismo filtro. Un valor raro cae a «Todo»
 * en vez de llegar al backend.
 */
export function parseHistoryKind(query: { kind?: string; type?: string }): PortfolioHistoryKind {
    const value = query.kind ?? query.type;
    return (HISTORY_KINDS as readonly string[]).includes(value ?? '')
        ? (value as PortfolioHistoryKind)
        : 'all';
}

/** Enlace a Movimientos conservando filtro y página (filtros y paginación). */
export function historyHref(kind: PortfolioHistoryKind, offset?: number): string {
    const params = new URLSearchParams({ tab: 'movimientos' });
    if (kind !== 'all') params.set('kind', kind);
    if (offset !== undefined && offset > 0) params.set('historyOffset', String(offset));
    return `/portfolio?${params.toString()}`;
}
