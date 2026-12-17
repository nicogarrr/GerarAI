import type { Metadata } from 'next';
import { Suspense } from 'react';
import nextDynamic from 'next/dynamic';
import { after } from 'next/server';
import { cookies } from 'next/headers';

import PersonalizedOverview from '@/components/PersonalizedOverview';
import SavedViewsBar from '@/components/share/SavedViewsBar';
// «Empieza aquí» solo se descarga en la primera entrada (sin nivel
// elegido): el panel de siempre no paga su JS ni el del selector.
const FirstRunGuide = nextDynamic(() => import('@/components/onboarding/FirstRunGuide'));
import { shouldShowFirstRun } from '@/lib/home/first-run';
import HomeMarketStrip from '@/components/market/HomeMarketStrip';
import EarningsDayStrip from '@/components/calendar/EarningsDayStrip';
import DiscoverWeekBlock from '@/components/discover/DiscoverWeekBlock';
import HomeThesisWatch from '@/components/home/HomeThesisWatch';
import { NewsLoadingSkeleton } from '@/components/LoadingState';
import { PortfolioNews } from './PortfolioNews';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { EXPERIENCE_MODE_COOKIE, hasExperienceModeChoice, parseExperienceModeChoice } from '@/lib/ui/experience-mode';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { getT } from '@/lib/i18n/server';
import { getFollowedEarnings } from '@/lib/actions/catalysts.actions';
import { recordProductEvent } from '@/lib/actions/product-events.actions';

// Forzar renderizado dinámico porque requiere datos de usuario
export const dynamic = 'force-dynamic';
export const revalidate = 0;

// La home es la raíz ("/"): el template de app/layout.tsx ("%s | GerarAI")
// repetiría la marca, así que el título va absoluto.
export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: { absolute: t('home.metadata.title') },
        description: t('home.metadata.description'),
    };
}

async function getUser() {
    try {
        return await requireAuthenticatedUser();
    } catch {
        return redirectToSignIn();
    }
}

export default async function Home({
    searchParams,
}: {
    searchParams: Promise<{ panel?: string | string[]; guia?: string | string[] }>;
}) {
    // Primera entrada: sin nivel de detalle elegido, quien acaba de ser
    // aprobado aterriza en «Empieza aquí» (resumen llano, riesgo y
    // diversificación, elección de nivel sin preselección y ruta corta),
    // no en el panel completo. Al elegir nivel —o con ?panel=1, que no
    // guarda ninguna elección— Inicio es el panel de siempre. Con
    // ?guia=1 (a donde lleva el selector al guardar el nivel) la guía se
    // queda para seguir la ruta corta, ya con el nivel elegido. La guía
    // no lee cartera ni resultados: no se lanzan esas lecturas.
    const user = await getUser();
    const cookieMode = (await cookies()).get(EXPERIENCE_MODE_COOKIE)?.value;
    const experienceChosen = hasExperienceModeChoice(user.experienceMode, cookieMode);
    const params = await searchParams;
    if (shouldShowFirstRun({ experienceChosen, panelParam: params.panel, guideParam: params.guia })) {
        after(() => recordProductEvent('app_opened', { surface: 'inicio' }));
        return (
            <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-[1600px] min-w-0 flex-col gap-6 overflow-x-clip sm:gap-8">
                <FirstRunGuide username={user.username} experienceMode={parseExperienceModeChoice(user.experienceMode) ?? parseExperienceModeChoice(cookieMode)} />
            </main>
        );
    }
    // Una sola lectura de resultados seguidos para la fila «resultados de
    // hoy» del resumen y la tira de días (A21), sin esperarla: el primer
    // pantallazo no depende de ella y cada bloque la suma
    // al llegar. Si falla, null y ambos bloques se omiten, como hacía la
    // tira sola.
    const earningsCalendar = getFollowedEarnings().catch(() => null);
    const userId = user.id;
    // Medición de recurrencia propia (sin trackers): una apertura de Inicio
    // por visita, tras responder para no pagar latencia en el primer pintado.
    after(() => recordProductEvent('app_opened', { surface: 'inicio' }));

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-[1600px] min-w-0 flex-col gap-6 overflow-x-clip sm:gap-8">
            {/*
                PersonalizedOverview no lleva <Suspense>: es un client component
                que pinta sus propios esqueletos, así que el fallback de servidor
                era código muerto (nunca se veía) y retrasaba el LCP. El único
                estado de carga de esta página es, por tanto, el de las secciones.

                NewsSection sí es un server component async: su <Suspense> es
                real y deja que las noticias lleguen por streaming al final del
                scroll, sin bloquear el resto del dashboard.
            */}
            {/* El calendario (logos grandes, lectura rápida) va entre Alertas y
                Watchlist: PersonalizedOverview lo pinta en su sitio. */}
            {/* Las vistas guardadas son utilidad secundaria: iban antes
                del h1 y empujaban título y «Qué ha cambiado» fuera de
                la primera pantalla móvil. Van tras el panel; las
                vistas preset siguen en «Personalizar» de la cabecera. */}
            <PersonalizedOverview
                userId={userId}
                initialLayout={user.homeLayout}
                experienceChosen={experienceChosen}
                earningsCalendar={earningsCalendar}
                afterToday={(
                    /* El contexto de mercado va tras «Qué ha cambiado», no
                       antes: en móvil la primera pantalla es lo personal.
                       No bloquea el resto: llega por streaming. */
                    <Suspense fallback={<div aria-hidden="true" className="h-24 animate-pulse rounded-lg bg-gray-900/40" />}>
                        <HomeMarketStrip />
                    </Suspense>
                )}
                afterAlerts={(
                    <>
                        {/* Suspense separados: la tira de resultados y «Esta
                            semana» leen calendarios distintos del backend;
                            en un solo boundary la más lenta retenía el
                            pintado de la otra aunque ya hubiera llegado. */}
                        <Suspense fallback={null}>
                            <EarningsDayStrip calendarPromise={earningsCalendar} />
                        </Suspense>
                        <Suspense fallback={null}>
                            <DiscoverWeekBlock />
                        </Suspense>
                        {/* Hitos de tus tesis: misma lectura que la ficha
                            (Cambios); sin hitos no pinta nada. */}
                        <HomeThesisWatch />
                    </>
                )}
                news={(
                    /* Último bloque por defecto y configurable como el
                       resto: su Suspense sigue siendo real (streaming). */
                    <Suspense fallback={<NewsLoadingSkeleton />}>
                        <PortfolioNews />
                    </Suspense>
                )}
            />
            <SavedViewsBar scope="dashboard" />
        </main>
    );
}
