import { ExternalLink } from 'lucide-react';
import { useId } from 'react';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import type { MacroEvent } from '@/lib/actions/macro-calendar.actions';
import { macroEventText } from '@/lib/calendar/macro-text';
import type { Locale } from '@/lib/i18n/locale';
import { formatClockTime } from '@/lib/format';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
/** Fallback español sin RequestScope (tests y render directo): el acceso es de main (lib/i18n/t). */
const esT: TiFn = t;

/** Badge de calidad del dato (OFICIAL): se conserva; no es una etiqueta de fuente. */
export function SourceBadge({ children }: { children: React.ReactNode }) {
    return <span className="rounded border border-teal-400/30 px-1.5 py-0.5 text-xs font-semibold uppercase text-teal-300">{children}</span>;
}

/** Fila de evento macro. El enlace del documento lleva icono y aria genérico:
    el nombre de la fuente queda en la API y no se pinta (patrón de #3527). */
export function MacroEventRow({ event, dateLabel, ti = esT, locale = 'es' }: { event: MacroEvent; dateLabel: string; ti?: TiFn; locale?: Locale }) {
    const id = useId();
    // El conector entrega una hora de pared HH:MM de Nueva York, no un instante.
    const easternTime = event.time_et && /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(event.time_et)
        ? formatClockTime(event.time_et, '', locale)
        : '';
    return (
        <li className="flex flex-wrap items-center gap-x-1 px-3 py-2 sm:gap-x-4 sm:gap-y-1 sm:px-4 sm:py-3">
            <span id={`${id}-when`} className="flex flex-1 flex-wrap items-baseline gap-x-2 sm:contents">
                <span className="text-xs whitespace-nowrap text-gray-400 sm:-order-1 sm:w-28 sm:text-sm sm:font-medium sm:text-gray-100">{dateLabel}</span>{' '}
                {easternTime && <span className="text-xs whitespace-nowrap text-gray-500">{easternTime} ET</span>}
            </span>
            <span id={`${id}-what`} className="order-last basis-full text-sm font-medium text-gray-100 sm:-order-1 sm:grow sm:basis-40 sm:font-normal sm:text-gray-200">
                {macroEventText(event.title, locale)}{' '}
                {event.detail ? (
                    <span className="block font-normal text-gray-500 sm:inline">
                        <span aria-hidden="true" className="hidden sm:inline">· </span>{macroEventText(event.detail, locale)}
                    </span>
                ) : null}
            </span>
            <a
                className="inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-lg px-2 text-gray-400 hover:bg-gray-800 hover:text-gray-200"
                href={event.source_url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={ti('calendar.macro.docAria')}
                aria-describedby={`${id}-when ${id}-what`}
            >
                <SourceBadge>{ti('calendar.macro.official')}</SourceBadge>
                <ExternalLink aria-hidden="true" className="h-4 w-4" />
            </a>
        </li>
    );
}
