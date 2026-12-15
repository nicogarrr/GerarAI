import type { Metadata } from 'next';
import Link from 'next/link';

import ServiceStatus from '@/components/support/ServiceStatus';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';
import { getBackendStatusSnapshot } from '@/lib/system/backend-status-probe';
import { isPublicSignedIn } from '@/lib/auth/public-session';

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    return publicPageMetadata({
        title: t('help.status.metaTitle'),
        description: t('help.status.metaDescription'),
        path: '/estado',
        locale,
    });
}

export const dynamic = 'force-dynamic';

/**
 * Página pública de estado: sin sesión, operativo/degradado/caído por
 * componente (web, motor, BD, caché, buscador, almacenamiento, pool,
 * trabajos, índice e IA), cruzando health + readiness del backend.
 * La sonda se espera en el servidor (misma caché de 5 s que
 * /api/backend-status) para que el HTML inicial ya diga el estado real:
 * antes el SSR solo pintaba «Comprobando…» y sin JS —o con JS lento—
 * la página que informa de una caída no informaba de nada (r33), y el
 * agregado solo miraba health, así que decía «Operativo» con
 * dependencias caídas que health no sondea (2026-12-14).
 */
export default async function EstadoPage() {
    const [t, initial, signedIn] = await Promise.all([getT(), getBackendStatusSnapshot(), isPublicSignedIn()]);
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-2xl px-4 py-12">
            <h1 className="text-3xl font-bold text-gray-100">{t('help.status.title')}</h1>
            <p className="mt-2 text-gray-400">{t('help.status.text')}</p>
            <div className="mt-8 rounded-lg border border-gray-700/50 bg-gray-800/60 p-6">
                <ServiceStatus initialStatus={initial.status} initialComponents={initial.components} initialFreshness={initial.freshness} initialHistory={initial.history} />
            </div>
            {signedIn ? (
                <p className="mt-6 text-sm text-gray-400">
                    <Link href="/inicio" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
                        {t('landing.header.dashboard')}
                    </Link>
                </p>
            ) : null}
            <p className="mt-6 text-sm text-gray-400">
                {t('help.status.problem')}{' '}
                <Link href="/help" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
                    {t('help.status.helpLink')}
                </Link>
            </p>
        </main>
    );
}
