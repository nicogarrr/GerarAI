// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { t as esT, type TranslationKey, type TranslationVars } from '../i18n/t.ts';

/** Traductor del idioma elegido; por defecto el español de referencia. */
type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;

/**
 * Nota visible cuando la última pasada del motor NO comparó la regla.
 *
 * El motor guarda el motivo en ``last_result.status``. Sin esta nota la tarjeta
 * solo dice «Motor: evaluada …» y parece que la regla se comprobó con datos
 * válidos y no se cumplía.
 * - ``skipped_stale_observation``: el último cierre es demasiado antiguo. La
 *   nota dice QUÉ cierre se guardó y con cuál se evaluará: antes decía «dato
 *   desactualizado» y no había forma de saber si faltaba un día o un mes.
 * - ``skipped_session_gap`` (#3274): falta una sesión entre los dos últimos
 *   cierres; comparar daría un movimiento de dos días como si fuera de uno.
 * Un status desconocido no lleva nota (el texto crudo no significa nada para
 * el usuario): no se inventa explicación.
 */
const NOTAS: Record<string, TranslationKey> = {
    skipped_session_gap: 'alerts.skipNote.sessionGap',
    // Split efectivo tras el último cierre guardado: su base (vieja o ya
    // ajustada) no se puede saber; no se compara hasta un cierre posterior.
    skipped_split_basis_unknown: 'alerts.skipNote.splitBasisUnknown',
    // Sesión en curso sin precio guardado de hoy: la variación de ayer no
    // se presenta como vigente; se espera al precio de la sesión.
    skipped_awaiting_session_price: 'alerts.skipNote.awaitingSessionPrice',
};

export function alertSkipNote(
    status: string | null | undefined,
    ti: TiFn = esT,
    opts: { date?: string | null } = {},
): string | null {
    if (status === 'skipped_stale_observation') {
        // Con fecha del cierre, la nota la nombra; sin ella no se inventa una
        // fecha: se declara que el cierre guardado es antiguo.
        return opts.date
            ? ti('alerts.skipNote.stale', { date: opts.date })
            : ti('alerts.skipNote.staleNoDate');
    }
    const key = status && Object.hasOwn(NOTAS, status) ? NOTAS[status] : undefined;
    return key ? ti(key) : null;
}
