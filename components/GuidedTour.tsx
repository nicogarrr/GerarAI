'use client';

import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import { isTourDone, markTourDone } from '@/lib/home/tour-state';
import { openBrain } from '@/lib/brain/open-brain';

/**
 * Tour guiado de primera vez: un tooltip «Paso N de 6» que recorre las
 * pestañas de la barra inferior (Inicio, Descubrir, Watchlist, Cerebro,
 * Cartera, Research) llevando al usuario a cada una con «Siguiente».
 * Sale una sola vez por usuario y navegador (lib/home/tour-state) y se
 * repite desde Ayuda con ?tour=1. Solo en móvil (md:hidden), que es donde
 * existe la barra de pestañas que guía el recorrido.
 */

// Claves literales (no plantillas): el guard estático de i18n
// (scripts/check-i18n.mjs) solo reconoce usos escritos al completo.
const STEPS = [
    { key: 'inicio', href: '/inicio', titleKey: 'nav.items.inicio', bodyKey: 'home.tour.inicioBody' },
    { key: 'discover', href: '/discover', titleKey: 'nav.items.discover', bodyKey: 'home.tour.discoverBody' },
    { key: 'watchlist', href: '/watchlist', titleKey: 'nav.items.watchlist', bodyKey: 'home.tour.watchlistBody' },
    { key: 'cerebro', href: null, titleKey: 'home.tour.cerebroTitle', bodyKey: 'home.tour.cerebroBody' },
    { key: 'cartera', href: '/portfolio', titleKey: 'nav.portfolio', bodyKey: 'home.tour.carteraBody' },
    { key: 'research', href: '/research', titleKey: 'nav.research', bodyKey: 'home.tour.researchBody' },
] as const;

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

export default function GuidedTour({ userId }: { userId: string }) {
    const t = useT();
    const router = useRouter();
    const pathname = usePathname();
    const searchParams = useSearchParams();
    const forced = searchParams.get('tour') === '1';
    const [step, setStep] = useState<number | null>(null);

    // Layout effect isomórfico (mismo patrón que la retirada de «Primeros
    // pasos», PersonalizedOverview): el arranque se decide ANTES del primer
    // pintado, sin parpadeo del tooltip.
     
    useIsoLayoutEffect(() => {
        // El tour ARRANCA solo en Inicio (reserva del auditor): no interrumpe
        // al aterrizar en otra ruta del shell. Una vez en marcha, navegar
        // entre pestañas no lo reinicia (`prev ?? 0`), porque el efecto se
        // vuelve a ejecutar al cambiar pathname.
        if (pathname !== '/inicio') return;
        if (forced) {
            setStep((prev) => prev ?? 0);
            return;
        }
        try {
            if (!isTourDone(window.localStorage, userId)) setStep((prev) => prev ?? 0);
        } catch {
            // Sin acceso a storage (modo privado estricto): se muestra igualmente esta sesión.
            setStep((prev) => prev ?? 0);
        }
    }, [forced, userId, pathname]);
     

    const finish = () => {
        try {
            markTourDone(window.localStorage, userId);
        } catch {
            // Sin storage: solo se oculta en esta sesión.
        }
        setStep(null);
    };

    // Gestión de foco: al abrirse y en cada paso, el foco entra en la acción
    // principal del diálogo. El diálogo es NO modal a propósito (sin
    // aria-modal): la barra inferior sigue usable porque el tour guía por
    // ella; declararlo modal sin trampa de foco sería peor (auditor).
    const primaryRef = useRef<HTMLButtonElement>(null);
    useEffect(() => {
        if (step !== null) primaryRef.current?.focus();
    }, [step]);

    // Escape equivale a «Saltar tour» (y persiste, como los botones).
    useEffect(() => {
        if (step === null) return;
        const onKey = (event: KeyboardEvent) => {
            if (event.key === 'Escape') finish();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
        // eslint-disable-next-line react-hooks/exhaustive-deps -- finish depende solo de userId; rearmar el listener con el paso basta.
    }, [step]);

    if (step === null) return null;

    const current = STEPS[step];
    const last = step === STEPS.length - 1;

    const next = () => {
        if (last) {
            finish();
            return;
        }
        const following = STEPS[step + 1];
        setStep(step + 1);
        if (following.href && pathname !== following.href) router.push(following.href);
        // El paso Cerebro no es una ruta: abre el chat (mismo gesto que el botón de la barra).
        if (following.key === 'cerebro') openBrain();
    };

    return (
        <div
            aria-label={t('home.tour.dialogAria')}
            className="fixed inset-x-3 bottom-[calc(5rem+env(safe-area-inset-bottom))] z-40 rounded-2xl border border-teal-500/50 bg-surface-1 p-4 shadow-2xl md:hidden"
            role="dialog"
        >
            <p className="text-xs font-semibold uppercase tracking-wide text-teal-300">
                {t('home.tour.progress', { n: step + 1 })}
            </p>
            <p className="mt-1 text-base font-semibold text-gray-100">{t(current.titleKey)}</p>
            <p className="mt-1 text-sm text-gray-300">{t(current.bodyKey)}</p>
            <div className="mt-3 flex items-center justify-between gap-3">
                <button
                    className="inline-flex min-h-[44px] items-center text-sm text-gray-400 hover:text-gray-200"
                    onClick={finish}
                    type="button"
                >
                    {t('home.tour.skip')}
                </button>
                <button
                    className="inline-flex min-h-[44px] items-center rounded-lg bg-teal-500 px-4 text-sm font-semibold text-teal-950 hover:bg-teal-400"
                    onClick={next}
                    ref={primaryRef}
                    type="button"
                >
                    {last ? t('home.tour.done') : t('home.tour.next')}
                </button>
            </div>
        </div>
    );
}
