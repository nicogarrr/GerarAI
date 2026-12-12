'use client';

import { useRouter } from 'next/navigation';
import { useTransition } from 'react';
import { useT } from '@/lib/i18n/client';

type SectorOption = { value: string; label: string };

/** Selector de sector del Mercado: navega a /screener?sector=<valor>.
 *  Sustituye a la nube de chips (8 botones ocupaban media pantalla en móvil).
 *
 *  La navegación es una transición RSC con el backend detrás: sin
 *  `useTransition` el clic no daba ninguna pista durante segundos y el
 *  título seguía en el sector anterior, así que el filtro parecía
 *  decorativo (auditorías 9/10/11). Ahora el select se deshabilita y
 *  muestra «Cargando...» hasta que la navegación confirma.
 */
export default function SectorSelect({ options, value, extraQuery }: { options: SectorOption[]; value: string; extraQuery?: string }) {
    const router = useRouter();
    const t = useT();
    const [isPending, startTransition] = useTransition();
    return (
        <div className="min-w-0">
            <label htmlFor="screener-sector" className="sr-only">{t('screener.sectorFilterLabel')}</label>
            <select
                id="screener-sector"
                value={value}
                disabled={isPending}
                aria-busy={isPending}
                onChange={(event) => {
                    const next = event.target.value;
                    startTransition(() => {
                        // extraQuery conserva el orden por columna al cambiar
                        // de sector (antes se perdía sin decir nada).
                        router.push(`/screener?sector=${encodeURIComponent(next)}${extraQuery ? `&${extraQuery}` : ''}`, { scroll: false });
                    });
                }}
                className="h-11 w-full min-w-0 rounded-md border border-gray-700 bg-gray-900 px-3 text-base text-gray-200 sm:h-9 sm:w-auto sm:min-w-[260px] sm:text-sm"
            >
                {options.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                ))}
            </select>
            {isPending ? <p role="status" className="mt-1 text-xs text-gray-500">{t('common.states.loading')}</p> : null}
        </div>
    );
}
