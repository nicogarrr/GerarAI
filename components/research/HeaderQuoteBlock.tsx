import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { CompanyHeaderQuote } from './CompanyHeaderQuote';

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
}: {
    market: Promise<CompanyMarketSnapshot>;
    quote?: Promise<ExtendedQuote | null>;
    compact: boolean;
}) {
    let snapshot: CompanyMarketSnapshot | null = null;
    try {
        snapshot = await market;
    } catch {
        snapshot = null;
    }
    if (!snapshot) return null;
    return (
        <div id="grafico" className="scroll-mt-6">
            <CompanyHeaderQuote compact={compact} snapshot={snapshot} initialQuote={quote} />
        </div>
    );
}
