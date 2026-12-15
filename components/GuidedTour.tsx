'use client';

import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import { markTourDone } from '@/lib/home/tour-state';
import { openBrain } from '@/lib/brain/open-brain';

/**
 * Tour guiado: un tooltip «Paso N de 6» que recorre las pestañas de la
 * barra inferior (Inicio, Descubrir, Watchlist, Cerebro, Cartera,
 * Research) llevando al usuario a cada una con «Siguiente». Ya NO arranca
 * solo al entrar (auditoría 5: competía con «Primeros pasos», el mercado
 * y la cartera por la primera pantalla, y robaba el foco): solo arranca
 * cuando se pide desde Ayuda con ?tour=1, y se repite desde ahí cuando
 * uno quiera. Se muestra TAMBIÉN en escritorio: el botón «Repetir el tour
 * de primera vez» de Ayuda lo promete en cualquier tamaño y en vivo (A12,
 * Persona 1, escritorio 1920 px, dos lecturas de /inicio?tour=1) no
 * aparecía nada porque el diálogo era solo móvil. Los pasos
 * navegan a rutas que existen en escritorio y el paso Cerebro abre el
 * chat; en escritorio el diálogo es una tarjeta anclada abajo a la
 * derecha en vez de una barra a todo lo ancho.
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
        // El tour ya NO arranca solo al entrar (auditoría 5): solo cuando
        // se pide con ?tour=1 (Ayuda). Sin esa petición no se muestra
        // nada, aunque no haya marca de tour hecho. Una vez en marcha,
        // navegar entre pestañas no lo reinicia (`prev ?? 0`), porque el
        // efecto se vuelve a ejecutar al cambiar pathname.
        if (pathname !== '/inicio') return;
        if (!forced) return;
        const url = new URL(window.location.href);
        // La petición es de un solo uso: Atrás o recargar no deben volver
        // a abrir el tour ni mover el foco tras saltarlo. Conservamos las
        // otras opciones de Inicio y no añadimos una entrada al historial.
        if (url.searchParams.get('tour') !== '1') return;
        setStep((prev) => prev ?? 0);
        url.searchParams.delete('tour');
        window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
    }, [forced, pathname]);
     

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

    // Mientras el tour está en marcha, el botón flotante del Cerebro se
    // aparta: comparte la esquina inferior derecha con esta tarjeta y la
    // tapaba (z-50 frente a z-40, captura de Nicolás 2026-12-13). La marca
    // en <body> es el contrato: GlobalBrain la observa y se oculta hasta
    // que el tour termina o se salta.
    useEffect(() => {
        if (step === null) return;
        document.body.dataset.guidedTour = 'active';
        return () => {
            delete document.body.dataset.guidedTour;
            if (STEPS[step].key === 'cerebro') window.dispatchEvent(new Event('gerarai:end-brain-preview'));
        };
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
            // Paso Cerebro: el panel se abre a la derecha (escritorio) y
            // acortado sobre esta tarjeta (móvil, ver GlobalBrainPanel
            // tourActive); la tarjeta se va a la izquierda y se estrecha
            // para no solapar ni el panel ni su campo de texto.
            className={`fixed left-[calc(0.75rem+env(safe-area-inset-left))] right-[calc(0.75rem+env(safe-area-inset-right))] bottom-[calc(5rem+env(safe-area-inset-bottom))] z-[60] rounded-2xl border border-teal-500/50 bg-surface-1 p-4 shadow-2xl md:inset-x-auto md:bottom-[calc(1.5rem+env(safe-area-inset-bottom))] ${current.key === 'cerebro' ? 'md:left-[calc(1.5rem+env(safe-area-inset-left))] md:w-[20rem]' : 'md:right-[calc(1.5rem+env(safe-area-inset-right))] md:w-[26rem]'}`}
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
                    data-brain-tour-next={current.key === 'cerebro' ? '' : undefined}
                    type="button"
                >
                    {last ? t('home.tour.done') : t('home.tour.next')}
                </button>
            </div>
        </div>
    );
}
