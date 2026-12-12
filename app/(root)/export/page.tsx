import type { Metadata } from 'next';
import Link from 'next/link';
import ExportView from '@/components/export/ExportView';
import ObsidianVaultCard from '@/components/export/ObsidianVaultCard';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('export.meta.title', 'export.meta.description');
}

export default async function ExportPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto flex max-w-6xl flex-col gap-6">
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <p className="text-sm font-semibold uppercase text-teal-300">{t('export.header.eyebrow')}</p>
                    <h1 className="mt-1 text-3xl font-bold text-gray-100">{t('export.header.title')}</h1>
                    {/* Alcance declarado: el título genérico «Exportación»
                        prometía la copia completa, que vive en Seguridad. */}
                    <p className="mt-2 max-w-3xl text-sm leading-6 text-gray-400">
                        {t('export.header.scope')}{' '}
                        <Link href="/security" className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">
                            {t('export.header.scopeLink')}
                        </Link>
                        .
                    </p>
                    <p className="mt-1 max-w-3xl text-sm leading-6 text-amber-200/90">
                        {t('export.header.sensitivity')}
                    </p>
                </div>
            </header>

            <ExportView />

            <ObsidianVaultCard />
        </main>
    );
}
