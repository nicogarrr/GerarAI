import type { ReactNode } from 'react';
import { InfoTip } from '@/components/ui/info-tip';

/**
 * Viñeta (i) de calendario/macro: el texto explicativo y los avisos de
 * cobertura viven dentro, íntegros, y la vista por defecto solo muestra
 * fechas y eventos. Cuando hay un aviso (fuente caída, copia guardada,
 * serie sin cifra) un punto gris junto a la viñeta lo señala sin pintar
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
                    className="pointer-events-none absolute right-0.5 top-0.5 size-2 rounded-full bg-gray-400"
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

/**
 * Series duplicadas o incompatibles bajo la misma etiqueta visible (mismo
 * nombre y territorio, cifras o periodos distintos del backend): se queda
 * una sola, la que aporta cifra y, entre ellas, la de periodo más reciente.
 * Sin esto salían dos filas idénticas en etiqueta con cifras que se
 * contradicen, sin forma de saber cuál vale.
 */
export function dedupeSeriesByLabel<T extends { valor: number | null; periodo: string | null; estado: string }>(
    items: T[], labelOf: (item: T) => string,
): T[] {
    const best = new Map<string, T>();
    for (const item of items) {
        const label = labelOf(item);
        const current = best.get(label);
        if (!current) { best.set(label, item); continue; }
        const itemWins = indicatorHasValue(item) !== indicatorHasValue(current)
            ? indicatorHasValue(item)
            : (item.periodo ?? '') > (current.periodo ?? '');
        if (itemWins) best.set(label, item);
    }
    return [...best.values()];
}

/** Vacío declarado en el cuerpo de la sección: motivo y reintento, nunca
 *  una sección que desaparece o queda en blanco sin decir por qué. */
export function CalendarEmptyState({ message, retryLabel, retryHref = '/macro-calendar' }: {
    message: string; retryLabel: string; retryHref?: string | null;
}) {
    return (
        <div role="status" className="mt-3 rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
            <p>{message}</p>
            {/* También si el destino es la URL actual: el reintento debe volver a leer. */}
            {retryHref ? (
                <a href={retryHref} className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                    {retryLabel}
                </a>
            ) : null}
        </div>
    );
}
