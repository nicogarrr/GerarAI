'use client';

import { useEffect, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import type { ThemeOrder } from '@/lib/market/themes';

/**
 * Conmutador YTD/1M con semántica de botón (Tester 6): el control cambia el
 * orden de la lista, no lleva a otra página, así que son <button> con
 * aria-pressed dentro de un grupo nombrado — no enlaces. El orden sigue en
 * la URL (?orden=1m), compartible, con router.replace sin mover el scroll.
 *
 * Auditoría 15-dic-2026: el clic en 1M parecía muerto (ni cambiaba la
 * métrica ni reordenaba). La navegación es a la misma ruta con otro
 * searchParam y el cuerpo llega por streaming tras Suspense: sin estado
 * optimista, el botón no daba ninguna señal hasta que el servidor
 * terminaba de recalcular, y la lista vieja seguía en pantalla. Ahora el
 * botón marca el orden pedido al instante (aria-pressed + aria-busy
 * mientras la navegación está en vuelo) y la página monta el Suspense con
 * key por orden, así el esqueleto sustituye a la lista anterior en vez de
 * fingir que nada ha pasado.
 */
export function ThemeOrderToggle({ order }: { order: ThemeOrder }) {
    const router = useRouter();
    const t = useT();
    const [isPending, startTransition] = useTransition();
    const [requested, setRequested] = useState<ThemeOrder | null>(null);
    // Cuando el servidor confirma el orden pedido, el optimista sobra.
    useEffect(() => {
        if (requested !== null && requested === order) setRequested(null);
    }, [order, requested]);
    const shown = requested ?? order;

    const button = (target: ThemeOrder, label: string) => (
        <button
            key={target}
            type="button"
            aria-pressed={shown === target}
            aria-busy={isPending && requested === target ? true : undefined}
            onClick={() => {
                if (shown === target) return;
                setRequested(target);
                startTransition(() => {
                    router.replace(target === 'ytd' ? '/temas' : '/temas?orden=1m', { scroll: false });
                });
            }}
            className={`inline-flex min-h-11 items-center rounded-lg px-4 text-sm font-medium ${
                shown === target
                    ? 'bg-teal-400/10 text-teal-300'
                    : 'text-gray-400 hover:bg-gray-800 hover:text-gray-100'
            } ${isPending && requested === target ? 'opacity-70' : ''}`}
        >
            {label}
        </button>
    );

    return (
        <div role="group" aria-label={t('themes.toggle.ariaLabel')} className="flex gap-1">
            {button('ytd', 'YTD')}
            {button('1m', '1M')}
        </div>
    );
}
