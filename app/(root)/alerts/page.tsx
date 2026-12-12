import type { Metadata } from 'next';
import Link from 'next/link';
import AlertsManager from '@/components/alerts/AlertsManager';
import DeliveryChannelsPanel from '@/components/alerts/DeliveryChannelsPanel';
import { PageHeader } from '@/components/ui/page-header';
import { JourneyHelpLink } from '@/components/help/JourneyHelpLink';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';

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
    try {
        userId = (await requireAuthenticatedUser()).id;
    } catch {
        userId = null;
    }
    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-7xl flex-col gap-6 xl:max-w-[1600px]">
            {/* Ancho de escritorio (A12): max-w-5xl dejaba ~450 px vacíos a cada
    lado a 1920 px y la lista de reglas se estiraba en vertical; mismo
    tope que /knowledge (W17) y que la ficha de research. */}
            <PageHeader
                title={ti('alerts.header.title')}
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <Link href="/settings/conexiones" className="inline-flex min-h-11 items-center text-sm text-teal-300 transition-colors hover:text-teal-200">{ti('alerts.header.channelsLink')}</Link>
                        <Link href="/calendar/resultados" className="inline-flex min-h-11 items-center text-sm text-gray-400 transition-colors hover:text-teal-200">{ti('alerts.header.resultsLink')}</Link>
                        <JourneyHelpLink journey="alertas" label={ti('alerts.helpJourney')} />
                    </div>
                }
            />

            <AlertsManager userId={userId} deliveryChannels={<DeliveryChannelsPanel />} />
        </main>
    );
}
