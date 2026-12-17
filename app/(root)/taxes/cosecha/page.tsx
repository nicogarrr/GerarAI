import type { Metadata } from 'next';
import { randomUUID } from 'node:crypto';
import { Receipt } from 'lucide-react';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import TaxHarvestView from '@/components/taxes/TaxHarvestView';
import BackendOffline from '@/components/system/BackendOffline';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { getTaxHarvest, type TaxRecord } from '@/lib/actions/taxes.actions';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { USER_TZ } from '@/lib/format';
import { getT } from '@/lib/i18n/server';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { isAuthError } from '@/lib/types/errors';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('taxes.harvest.metaTitle'),
        description: t('taxes.harvest.metaDescription'),
    };
}

type PageProps = {
    searchParams: Promise<{ force?: string }>;
};

export default async function TaxHarvestPage({ searchParams }: PageProps) {
    const t = await getT();
    try {
        await requireAuthenticatedUser();
    } catch {
        return redirectToSignIn();
    }
    // El año fiscal del USUARIO (Europe/Madrid), no el del runner: la cosecha
    // solo se calcula para el ejercicio en curso (ver tax_harvest_service).
    const fiscalYear = Number(new Intl.DateTimeFormat('en-CA', { timeZone: USER_TZ, year: 'numeric' }).format(new Date()));
    const force = (await searchParams)?.force === '1';
    let harvest: TaxRecord;
    try {
        harvest = await getTaxHarvest(fiscalYear, force);
    } catch (error) {
        if (isAuthError(error)) throw error;
        const waitSeconds = researchRateLimitWaitSeconds(error);
        if (waitSeconds !== null) return <ResearchRateLimited key={randomUUID()} waitSeconds={waitSeconds} />;
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature={t('taxes.meta.backendFeature')} retryHref={`/taxes/cosecha${force ? '?force=1' : ''}`} />;
        }
        // La propia respuesta válida declara si el escaneo está disponible.
        // Un rechazo no equivale a «sin informe fiscal» ni a «sin candidatos».
        throw error;
    }

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <p className="text-sm font-semibold uppercase text-teal-300">{t('taxes.harvest.eyebrow')}</p>
                    <h1 className="mt-1 flex items-center gap-1 text-3xl font-bold text-gray-100">{t('taxes.harvest.title')}<InfoTip label={t('taxes.harvest.title')}><p>{t('taxes.harvest.intro')}</p></InfoTip></h1>
                </div>
                <div className="flex items-center gap-2 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2 text-sm text-gray-300">
                    <Receipt className="h-4 w-4 text-teal-300" />
                    {t('taxes.header.yearBadge', { year: fiscalYear })}
                </div>
            </header>

            <TaxHarvestView harvest={harvest} year={fiscalYear} force={force} />

            <p className="text-sm text-gray-500">
                <Link href="/taxes?tab=cosecha" className="text-teal-300 underline underline-offset-2">
                    {t('taxes.harvest.backToTaxes')}
                </Link>
            </p>
        </main>
    );
}
