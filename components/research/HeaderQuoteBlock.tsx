import type { ReactNode } from 'react';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { CompanyHeaderQuote } from './CompanyHeaderQuote';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { horizonDefaults } from '@/lib/profile/horizon';

/**
 * Bloque de cotizacion de la cabecera de /research/[ticker]. Espera el market
 * DENTRO de su <Suspense> (la pagina ya no lo espera antes de devolver el arbol).
 * Si el proveedor falla, el bloque se omite: nunca se fabrica un precio ni se
 * pinta un valor de relleno (misma degradacion que antes, fuera de overview).
 */
export async function HeaderQuoteBlock({
    market,
    quote,
    compact,
    decision,
}: {
    market: Promise<CompanyMarketSnapshot>;
    quote?: Promise<ExtendedQuote | null>;
    compact: boolean;
    /** Decisión compacta (<xl): se pinta tras el precio, antes de OHLC/gráfico. */
    decision?: ReactNode;
}) {
    let snapshot: CompanyMarketSnapshot | null = null;
    try {
        snapshot = await market;
    } catch {
        snapshot = null;
    }
    // Sin market no hay precio que pintar (nunca uno fabricado), pero la
    // decisión de la tesis sigue siendo válida y no desaparece con él.
    if (!snapshot) return decision ? <>{decision}</> : null;
    // El horizonte guardado fija rango y tipo de gráfico por defecto de la
    // ficha (intradía 1D/velas, largo 1A/línea); sin sesión o sin elección,
    // medio (1M/línea), como hasta ahora. Nunca excluye rangos.
    const horizon = compact ? null : await requireAuthenticatedUser().then((u) => u.tradingHorizon).catch(() => null);
    const defaults = horizonDefaults(horizon);
    return (
        <div id="grafico" className="scroll-mt-6">
            <CompanyHeaderQuote compact={compact} snapshot={snapshot} initialQuote={quote} defaultRange={defaults.chartRange} defaultChartType={defaults.chartType}>{decision}</CompanyHeaderQuote>
        </div>
    );
}
