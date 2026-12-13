import type { Metadata } from 'next';
import { Receipt } from 'lucide-react';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import TaxHarvestView from '@/components/taxes/TaxHarvestView';
import BackendOffline from '@/components/system/BackendOffline';
import { getTaxHarvest, type TaxRecord } from '@/lib/actions/taxes.actions';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { USER_TZ } from '@/lib/format';
import { getT } from '@/lib/i18n/server';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { isAppError, isAuthError } from '@/lib/types/errors';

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

/** Una lectura que aísla su fallo: null es "no hay dato", no "backend caído". */
type Read<T> = { value: T; error: unknown };

function read<T>(promise: Promise<T>, fallback: T): Promise<Read<T>> {
    return promise
        .then((value) => ({ value, error: null }))
        .catch((error: unknown) => ({ value: fallback, error }));
}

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
    const harvestRead = await read(getTaxHarvest(fiscalYear, force), null as TaxRecord | null);
    const { error } = harvestRead;
    if (error && isAuthError(error)) throw error;
    if (error && isBackendUnavailableError(error)) {
        return <BackendOffline feature={t('taxes.meta.backendFeature')} retryHref={`/taxes/cosecha${force ? '?force=1' : ''}`} />;
    }
    // Un 4xx (p. ej. ejercicio fuera de rango) no es el motor caído: se
    // propaga en vez de pintar un informe vacío como si no hubiera nada.
    // (El código se extrae a variable: la heurística de check-i18n lee el
    // `error.statusCode` entre `>` y `<` como texto visible en español.)
    const statusCode = isAppError(error) ? error.statusCode : 0;
    if (error && !(statusCode >= 400 && statusCode < 500)) throw error;
    const harvest = error ? null : harvestRead.value;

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
