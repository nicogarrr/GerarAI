'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';

import { VIEW_PREFS_EVENT } from '@/lib/ui/view-prefs-spec';

export type ColumnToggleColumn = {
    key: string;
    label: string;
    /** Las prioritarias se ven por defecto tambien en movil; el resto arranca oculta en <md. */
    priority?: boolean;
};

type Props = {
    tableId: string;
    columns: ColumnToggleColumn[];
    labels: { button: string; reset: string };
    children: React.ReactNode;
};

const MOBILE_QUERY = '(max-width: 767px)';

const storageKey = (tableId: string) => `cols:${tableId}`;

/** Sin eleccion guardada: en movil se ocultan las no prioritarias; en >=md se ve todo. */
function defaultHidden(columns: ColumnToggleColumn[]): string[] {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return [];
    if (!window.matchMedia(MOBILE_QUERY).matches) return [];
    return columns.filter((c) => !c.priority).map((c) => c.key);
}

/** Lee la eleccion guardada; null si no hay o esta corrupta (coge el default). */
function readStored(tableId: string, columns: ColumnToggleColumn[]): string[] | null {
    try {
        const raw = window.localStorage.getItem(storageKey(tableId));
        if (raw === null) return null;
        const parsed: unknown = JSON.parse(raw);
        if (!Array.isArray(parsed)) return null;
        const valid = new Set(columns.map((c) => c.key));
        return parsed.filter((k): k is string => typeof k === 'string' && valid.has(k));
    } catch {
        return null;
    }
}

/**
 * Conmutador de columnas (B4): envuelve la tabla y oculta/muestra columnas
 * poniendo `data-hidden` en el contenedor; las reglas CSS estaticas de
 * globals.css hacen el resto (Tailwind no genera clases interpoladas, asi que
 * cada tabla+clave tiene su regla escrita a mano). La eleccion persiste en
 * localStorage (`cols:<tableId>`) y manda en todos los viewports; sin eleccion,
 * el default depende del ancho. "Restablecer" borra la eleccion y vuelve al
 * default del viewport actual.
 *
 * La tabla llega como children renderizada en servidor: aqui no se toca el DOM
 * ajeno, solo el atributo del contenedor propio. El estado inicial es [] en
 * SSR y primer render (sin mismatch de hidratacion); la eleccion se aplica en
 * el efecto, tras hidratar.
 */
export default function ColumnToggle({ tableId, columns, labels, children }: Props) {
    const [hidden, setHidden] = useState<string[]>([]);

    // columns llega como array nuevo en cada render: depender de su identidad
    // releia localStorage y reaplicaba el default en cada render (parpadeo de
    // columnas). La clave estable solo cambia si cambian claves/prioridades.
    const columnsKey = columns.map((c) => `${c.key}${c.priority ? '*' : ''}`).join(',');
    const stableColumns = useMemo(
        () => columnsKey.split(',').filter(Boolean).map((entry) => ({ key: entry.replace('*', ''), label: entry, priority: entry.endsWith('*') })),
        [columnsKey],
    );
    useEffect(() => {
        // La eleccion guardada (localStorage) y el default por viewport solo
        // existen en el navegador: se aplican tras montar, en microtarea para
        // no setear estado sincronamente dentro del efecto (mismo patron que
        // components/pwa/InstallApp.tsx).
        queueMicrotask(() => {
            setHidden(readStored(tableId, stableColumns) ?? defaultHidden(stableColumns));
        });
        // La cuenta puede aplicar otra elección tras montar (P2.6): releer.
        const onViewPrefs = () => {
            setHidden(readStored(tableId, stableColumns) ?? defaultHidden(stableColumns));
        };
        window.addEventListener(VIEW_PREFS_EVENT, onViewPrefs);
        return () => window.removeEventListener(VIEW_PREFS_EVENT, onViewPrefs);
    }, [tableId, stableColumns]);

    const persist = useCallback(
        (next: string[]) => {
            setHidden(next);
            try {
                window.localStorage.setItem(storageKey(tableId), JSON.stringify(next));
            } catch {
                // Sin storage (modo privado estricto): la eleccion vive solo en memoria.
            }
            // La elección sigue a la cuenta (P2.6, view-prefs-sync escucha).
            window.dispatchEvent(new Event(VIEW_PREFS_EVENT));
        },
        [tableId],
    );

    const toggle = useCallback(
        (key: string) => {
            const next = hidden.includes(key) ? hidden.filter((k) => k !== key) : [...hidden, key];
            persist(next);
        },
        [hidden, persist],
    );

    const reset = useCallback(() => {
        try {
            window.localStorage.removeItem(storageKey(tableId));
        } catch {
            // Igual que arriba: sin storage solo se resetea el estado en memoria.
        }
        setHidden(defaultHidden(stableColumns));
        window.dispatchEvent(new Event(VIEW_PREFS_EVENT));
    }, [tableId, stableColumns]);

    return (
        <div data-coltoggle={tableId} data-hidden={hidden.join(' ')}>
            <details className="relative mb-2 text-right">
                <summary className="inline-flex min-h-[44px] cursor-pointer list-none items-center rounded-lg border border-gray-700/60 px-4 text-sm text-gray-300 transition-colors hover:bg-surface-2/60 [&::-webkit-details-marker]:hidden">
                    {labels.button}
                </summary>
                <div className="absolute right-0 z-20 mt-1 w-56 rounded-lg border border-gray-700/60 bg-surface-1 p-3 text-left shadow-lg shadow-black/30">
                    {columns.map((c) => (
                        <label
                            key={c.key}
                            className="flex min-h-[44px] cursor-pointer items-center gap-2 text-sm text-gray-200"
                        >
                            <input
                                type="checkbox"
                                checked={!hidden.includes(c.key)}
                                onChange={() => toggle(c.key)}
                                className="h-4 w-4 accent-teal-400"
                            />
                            {c.label}
                        </label>
                    ))}
                    <button
                        type="button"
                        onClick={reset}
                        className="mt-2 min-h-[44px] w-full rounded-lg border border-gray-700/60 text-sm text-gray-300 transition-colors hover:bg-surface-2/60"
                    >
                        {labels.reset}
                    </button>
                </div>
            </details>
            {children}
        </div>
    );
}
