import Link from 'next/link';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { getWatchlistNew13f } from '@/lib/actions/watchlist-new-13f.actions';
import { mapNewPositions, rowsWith13fData } from '@/lib/watchlist/new-13f';
import New13fSummary from './New13fSummary';

export default async function New13fSection({ promise, t }: {
    promise: ReturnType<typeof getWatchlistNew13f>;
    t: TranslateFn;
}) {
    const result = await promise;
    const rows = rowsWith13fData((result.data ?? []).map(item => mapNewPositions(item.ticker, item)));
    // Vacía = sin ningún ticker con dato: la sección se oculta entera en vez
    // de listar «Sin datos» por ticker (auditoría 7, hallazgo 12). Si el
    // servicio falló, el aviso de no disponible sí se muestra.
    if (!result.unavailable && rows.length === 0) return null;
    // Auditoría 5 (11-dic-2026): si TODAS las filas son «Sin datos», la
    // sección pintaba una fila por ticker sin aportar nada; se oculta entera.
    // Las filas con dato real (ok o count_only) la mantienen visible.
    if (!result.unavailable && rows.length > 0 && rows.every((row) => row.status === 'no_data')) return null;
    return <section className="rounded-xl border border-gray-700/60 bg-gray-900/60 p-4">
        <h2 className="text-sm font-semibold text-gray-200">{t('watchlist.new13f.title')}</h2>
        {result.unavailable ? <p role="status" className="mt-2 text-xs text-gray-400">{t('watchlist.new13f.unavailable')}</p> : (
            <ul className="mt-2 space-y-2">
                {rows.map(row => <li key={row.ticker} className="flex min-w-0 items-baseline gap-3">
                    {/* Táctil: la fila mide 28 px de paso (texto 20 + hueco 8), así que 44 px
                        solaparía el ticker vecino. -my-1.5/py-1.5 da 32 px de alto sin cambiar
                        el ritmo visual. Ancho: medido en prod a 375px (3-dic-2026), los tickers
                        de 2 letras (BN, CB, KO, MA) quedaban en 17 px, por debajo del mínimo
                        WCAG 2.5.8 (24 px) que esta nota cita; -mx-1.5/px-1.5 suma 12 px de área
                        táctil (>=29 px) dentro del gap-3 sin mover el texto. */}
                    <Link prefetch={false} href={`/research/${encodeURIComponent(row.ticker)}`} className="-mx-1.5 -my-1.5 shrink-0 px-1.5 py-1.5 font-mono text-sm font-bold text-gray-200">{row.ticker}</Link>
                    <New13fSummary data={row} />
                </li>)}
            </ul>
        )}
    </section>;
}
