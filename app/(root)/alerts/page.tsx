import type { Metadata } from 'next';
import { Suspense } from 'react';
import Link from 'next/link';
import { CalendarDays, Cable, ChevronDown } from 'lucide-react';
import AlertsManager from '@/components/alerts/AlertsManager';
import PortfolioXray from '@/components/portfolio/PortfolioXray';
import { getPortfolioXray } from '@/lib/actions/portfolio.actions';
import CombinedAlertPanel from '@/components/alerts/CombinedAlertPanel';
import DeliveryChannelsPanel from '@/components/alerts/DeliveryChannelsPanel';
import SessionBriefingsToggle from '@/components/alerts/SessionBriefingsToggle';
import { PageHeader } from '@/components/ui/page-header';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { getLocale, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { horizonDefaults } from '@/lib/profile/horizon';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('alerts.meta.title', 'alerts.meta.description');
}

export default async function AlertsPage() {
    const ti = await getT();
    // La copia guardada de alertas pertenece a la sesión de esta pestaña: sin
    // sesión no hay clave y el gestor muestra su error de sesión como hoy.
    let userId: string | null = null;
    let horizon = null;
    try {
        const user = await requireAuthenticatedUser();
        userId = user.id;
        horizon = user.tradingHorizon;
    } catch {
        userId = null;
    }
    const actionsLabel = ti('alerts.view.menuEllipsis');
    const actions = (
        <div className="flex flex-col gap-1 text-sm text-gray-300 lg:flex-row lg:flex-wrap lg:items-center lg:gap-4">
            <Link href="/settings/conexiones" className="inline-flex min-h-11 items-center gap-2 rounded-md hover:text-teal-200">
                <Cable aria-hidden="true" className="size-4 shrink-0 text-teal-300" />
                {ti('alerts.header.channelsLink')}
            </Link>
            <Link href="/calendar/resultados" className="inline-flex min-h-11 items-center gap-2 rounded-md hover:text-teal-200">
                <CalendarDays aria-hidden="true" className="size-4 shrink-0 text-teal-300" />
                {ti('alerts.header.resultsLink')}
            </Link>
        </div>
    );

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-[1600px] flex-col gap-4 lg:gap-6">
            <div className="flex flex-wrap items-end justify-between gap-2">
                <PageHeader title={ti('alerts.header.title')} className="border-0 pb-0" />
                <div className="hidden lg:block">{actions}</div>
                <Popover>
                    <PopoverTrigger className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:border-gray-500 focus-visible:outline-teal-300 lg:hidden">
                        {actionsLabel}
                        <ChevronDown aria-hidden="true" className="size-4" />
                    </PopoverTrigger>
                    <PopoverContent
                        align="end"
                        collisionPadding={12}
                        aria-label={actionsLabel}
                        className="max-h-[var(--radix-popover-content-available-height)] w-72 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-xl border-gray-700 bg-surface-1 px-4 py-2 lg:hidden"
                    >
                        {actions}
                    </PopoverContent>
                </Popover>
            </div>

            {/* Lo primero en /alerts es lo que ha saltado y tus reglas:
                la radiografía de cartera es la misma tarjeta de Cartera
                (contexto, no la tarea de esta pantalla) y va tras el
                gestor, para que en móvil no empuje las disparadas fuera
                de la primera pantalla. */}
            <AlertsManager
                userId={userId}
                deliveryChannels={(
                    <>
                        <SessionBriefingsToggle />
                        <DeliveryChannelsPanel />
                    </>
                )}
                defaultAlertType={horizonDefaults(horizon).alertType}
            />
            {userId ? (
                <Suspense fallback={null}>
                    <PortfolioXraySection />
                </Suspense>
            ) : null}
            {/* Alertas combinadas y por cruce de medias: encendidas por
                defecto en el motor (ALERTAS_COMBINADAS_ENABLED); sin puerta
                env en la UI (2026-12-15): el panel se monta siempre y el
                backend decide. */}
            <CombinedAlertPanel />
        </main>
    );
}

/** X-ray de cartera en lectura: la misma evaluación que la tarjeta de
 * Cartera, sin crear alertas persistidas. En streaming para no retrasar
 * Alertas; un fallo simplemente no pinta la sección. */
async function PortfolioXraySection() {
    const [xray, locale] = await Promise.all([getPortfolioXray().catch(() => null), getLocale()]);
    return <PortfolioXray locale={locale} xray={xray} variant="alerts" />;
}
