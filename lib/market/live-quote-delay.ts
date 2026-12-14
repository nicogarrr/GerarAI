/**
 * Clase de retraso PUBLICADA por el proveedor para la plaza de cada símbolo
 * del panel en vivo, y estado de frescura por fila.
 *
 * Distinción deliberada (carril frescura/intradía, 14-dic-2026):
 * - `publishedDelayMinutes` es SOLO lo que Yahoo publica como estimación para
 *   la plaza (acciones: 15 min en .MC/.PA/.DE/.AS y 20 min en .L/.MI). La
 *   nota del grupo lo presenta así ("según las estimaciones publicadas por
 *   Yahoo") y el guard live-markets-delay-notes-guard.test.ts lo fija.
 * - Índices, futuros, materias y divisas NO tienen clase publicada
 *   verificada en este módulo: null = sin clase publicada. Su nota declara
 *   lo MEDIDO en lenguaje de usuario, nunca "tiempo real": un 0-36 s
 *   observado en divisas o índices USA es una medida puntual, no un derecho
 *   de tiempo real. La etiqueta de "clase sin publicar" del panel se limita
 *   a las acciones, donde la nota remite a la clase de cada plaza.
 * - `liveRowDelayState` compara la edad OBSERVADA de la fila con la clase
 *   publicada. NUNCA infiere "cierre": sin calendario de sesión probado
 *   (festivos y zonas incluidos) una fila vieja del mismo día es "más antigua
 *   que la clase publicada" (causa desconocida) y una de otro día es "dato
 *   del {día}" (último dato disponible), que ya pinta el panel.
 *
 * Módulo PURO: sin imports de servidor, para probarlo con node --test.
 */
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import type { LiveQuoteSpec } from './live-quotes.ts';

/**
 * Minutos de retraso publicados por Yahoo por sufijo de plaza (acciones),
 * según https://help.yahoo.com/kb/SLN2310.html (verificado 14-dic-2026):
 * 15 min en .MC/.PA/.DE/.AS, 20 min en .L/.MI y dato inmediato (0) en las
 * nórdicas Nasdaq OMX (.HE/.ST/.CO). Un 0 es la CLASE PUBLICADA, no una
 * garantía de tiempo real: la hora de cada fila sigue mandando.
 */
const STOCK_PUBLISHED_DELAY_MINUTES: Record<string, number> = {
    '.MC': 15,
    '.PA': 15,
    '.DE': 15,
    '.AS': 15,
    '.L': 20,
    '.MI': 20,
    '.HE': 0,
    '.ST': 0,
    '.CO': 0,
};

/**
 * Minutos de retraso publicados por el proveedor para ESTE símbolo, o null
 * si no hay clase publicada verificada (índices, futuros, materias, divisas
 * y las plazas nórdicas): desconocida, nunca "tiempo real".
 */
export function publishedDelayMinutes(spec: Pick<LiveQuoteSpec, 'symbol' | 'kind'>): number | null {
    if (spec.kind !== 'accion') return null;
    const dot = spec.symbol.lastIndexOf('.');
    if (dot < 0) return null;
    return STOCK_PUBLISHED_DELAY_MINUTES[spec.symbol.slice(dot)] ?? null;
}

/**
 * Holgura sobre la clase publicada antes de etiquetar la fila como más
 * antigua: las medidas en sesión llegaban con 0:01-0:43 de exceso sobre la
 * clase (11-dic-2026) y el rótulo de edad late cada 30 s. 3 min absorben ese
 * jitter sin ocultar anomalías como DOM.MC (22m43s medidos el 11-dic).
 */
export const PUBLISHED_DELAY_GRACE_MINUTES = 3;

export type LiveRowDelayState =
    /** Sin cotización del proveedor para esta fila. */
    | 'no-quote'
    /** Timestamp ausente, inválido o posterior a la descarga: frescura desconocida. */
    | 'no-time'
    /** La cotización es de otro día: último dato disponible, no "cierre" probado. */
    | 'earlier-date'
    /** Edad observada dentro de la clase publicada (+ holgura). */
    | 'within-published'
    /** Edad observada mayor que la clase publicada (+ holgura): causa desconocida. */
    | 'older-than-published'
    /** El proveedor no publica clase de retraso para esta plaza/grupo. */
    | 'class-unknown';

/**
 * Estado de frescura de una fila, por plaza y con la edad observada. El
 * panel le pasa lo que ya calcula (timestamp validado, edad y si el día de
 * la cotización es el día de referencia en Madrid) para no duplicar relojes.
 */
export function liveRowDelayState(
    spec: Pick<LiveQuoteSpec, 'symbol' | 'kind'>,
    args: { hasQuote: boolean; timed: boolean; ageSeconds: number | null; sameDay: boolean },
): LiveRowDelayState {
    if (!args.hasQuote) return 'no-quote';
    if (!args.timed || args.ageSeconds === null) return 'no-time';
    if (!args.sameDay) return 'earlier-date';
    const published = publishedDelayMinutes(spec);
    if (published === null) return 'class-unknown';
    return args.ageSeconds > (published + PUBLISHED_DELAY_GRACE_MINUTES) * 60
        ? 'older-than-published'
        : 'within-published';
}
