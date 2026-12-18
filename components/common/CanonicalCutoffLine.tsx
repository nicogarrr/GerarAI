import { createFormatters } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { canonicalCutoff, type CanonicalCutoff } from '@/lib/market/canonical-cutoff';

/**
 * La única declaración de fecha de corte de una superficie de precios:
 * «Fecha de corte: 17 dic 2026 · 24 de 25 precios de ese cierre o
 * posteriores; 1 de sesiones anteriores (11 dic 2026–11 dic 2026)».
 *
 * Sustituye a las declaraciones por superficie (la moda de Explorar,
 * la fecha solo por fila en watchlist/Inicio, el rango en Mercados):
 * el corte es el mismo en todas —la última sesión cuyo cierre ya
 * debería existir— y lo que difiere de él se cuenta, no se mezcla en
 * silencio ni se presenta como foto única. Sin precios no hay nada
 * que fechar y no se pinta.
 */
export default function CanonicalCutoffLine({
    locale = DEFAULT_LOCALE,
    values,
    summary,
    source,
    className = '',
}: {
    locale?: Locale;
    /** Sesiones declaradas por los precios visibles (YYYY-MM-DD o ISO). */
    values?: readonly (string | null | undefined)[];
    /** Resumen ya calculado por la superficie (p. ej. para juzgar filas). */
    summary?: CanonicalCutoff;
    /** Fuente común ya rotulada, si consta. */
    source?: string | null;
    className?: string;
}) {
    const t = createTranslator(locale);
    const fmt = createFormatters(locale);
    if (!summary && !values) {
        // Aún sin sesiones que contar (streaming): el corte ya se
        // declara; los conteos llegan con las filas, sin inventarlos.
        const { cutoff } = canonicalCutoff([]);
        return (
            <p className={`text-sm tabular-nums text-gray-400 ${className}`} role="status" data-testid="canonical-cutoff" data-cutoff={cutoff}>
                {t('ui.dataState.cutoff.only', { date: fmt.formatMarketDate(cutoff) })}
            </p>
        );
    }
    const cut = summary ?? canonicalCutoff(values ?? []);
    if (cut.total === 0) {
        // Sin precios no hay corte que declarar; solo la superficie que
        // pasa `source` (aunque sea null) declara la procedencia ausente.
        if (source === undefined) return null;
        const emptySource = source?.trim() ? source.trim() : null;
        return (
            <p className={`text-sm tabular-nums text-gray-400 ${className}`} role="status" data-testid="canonical-cutoff">
                {emptySource ? t('ui.dataState.source', { source: emptySource }) : t('ui.dataState.sourceUnknown')}
            </p>
        );
    }
    const date = (day: string) => fmt.formatMarketDate(day);
    const parts: string[] = [];
    if (cut.dated === 0) {
        parts.push(t('ui.dataState.cutoff.undatedOnly', { date: date(cut.cutoff) }));
    } else if (cut.complete) {
        parts.push(t('ui.dataState.cutoff.complete', { date: date(cut.cutoff), total: cut.total }));
    } else if (cut.older === 0) {
        // Ninguno anterior: lo único que falta es la sesión de algunos.
        parts.push(t('ui.dataState.cutoff.partial', {
            date: date(cut.cutoff),
            fresh: cut.atOrAfterCutoff,
            total: cut.total,
        }));
        if (cut.undated > 0) {
            parts.push(t('ui.dataState.cutoff.undated', { count: cut.undated }));
        }
    } else {
        parts.push(t('ui.dataState.cutoff.mixed', {
            date: date(cut.cutoff),
            fresh: cut.atOrAfterCutoff,
            total: cut.total,
            older: cut.older,
            from: date(cut.oldestOlder ?? cut.oldest ?? cut.cutoff),
            to: date(cut.latestOlder ?? cut.latest ?? cut.cutoff),
        }));
        if (cut.undated > 0) {
            parts.push(t('ui.dataState.cutoff.undated', { count: cut.undated }));
        }
    }
    const sourceText = source?.trim() ? source.trim() : null;
    if (sourceText) parts.push(t('ui.dataState.source', { source: sourceText }));
    return (
        <p
            className={`text-sm tabular-nums ${cut.complete ? 'text-gray-400' : 'font-medium text-gray-300'} ${className}`}
            role="status"
            data-testid="canonical-cutoff"
            data-cutoff={cut.cutoff}
        >
            {parts.join(' · ')}
        </p>
    );
}
