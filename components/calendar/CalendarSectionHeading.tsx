import type { ReactNode } from 'react';
import { InfoTip } from '@/components/ui/info-tip';

/**
 * Viñeta (i) de calendario/macro: el texto explicativo y los avisos de
 * cobertura viven dentro, íntegros, y la vista por defecto solo muestra
 * fechas y eventos. Cuando hay un aviso (fuente caída, copia guardada,
 * serie sin cifra) un punto ámbar junto a la viñeta lo señala sin pintar
 * el bloque amarillo entero; la etiqueta accesible también lo dice.
 */
export function CalendarInfoTip({ label, alert = false, alertLabel, children }: {
    label: string;
    alert?: boolean;
    /** Texto accesible del aviso («hay avisos de cobertura»). */
    alertLabel?: string;
    children: ReactNode;
}) {
    return (
        <span className="relative inline-flex shrink-0 items-center align-middle">
            <InfoTip label={alert && alertLabel ? `${label} — ${alertLabel}` : label}>{children}</InfoTip>
            {alert ? (
                <span
                    aria-hidden="true"
                    data-testid="calendar-alert-dot"
                    className="pointer-events-none absolute right-0.5 top-0.5 size-2 rounded-full bg-amber-400"
                />
            ) : null}
        </span>
    );
}

/** Título de sección con su viñeta (i) al lado (fuera del h2: el nombre
 *  accesible de la sección sigue siendo solo el título). */
export function CalendarSectionHeading({ id, title, alert = false, alertLabel, className = 'text-xl font-semibold text-gray-100', children }: {
    id?: string;
    title: string;
    alert?: boolean;
    alertLabel?: string;
    className?: string;
    children?: ReactNode;
}) {
    return (
        <div className="flex items-center gap-1">
            <h2 id={id} className={className}>{title}</h2>
            {children ? <CalendarInfoTip label={title} alert={alert} alertLabel={alertLabel}>{children}</CalendarInfoTip> : null}
        </div>
    );
}

/** Una serie macro aporta cifra solo con valor, periodo y estado usable. */
export function indicatorHasValue(item: { valor: number | null; periodo: string | null; estado: string }): boolean {
    return item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
}
