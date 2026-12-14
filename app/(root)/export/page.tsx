import type { Metadata } from 'next';
import { InfoTip } from '@/components/ui/info-tip';
import Link from 'next/link';
import ExportView from '@/components/export/ExportView';
import { MonthlyReportCard } from '@/components/export/MonthlyReportCard';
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
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <p className="text-sm font-semibold uppercase text-teal-300">{t('export.header.eyebrow')}</p>
                    <h1 className="mt-1 flex items-center gap-1 text-3xl font-bold text-gray-100">{t('export.header.title')}<InfoTip label={t('export.header.title')}><p>{t('export.header.scope')}{' '}<Link href="/security" className="font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('export.header.scopeLink')}</Link>.</p><p>{t('export.header.sensitivity')}</p></InfoTip></h1>
                    {/* Alcance declarado: el título genérico «Exportación»
                        prometía la copia completa, que vive en Seguridad. */}
                </div>
            </header>

            <MonthlyReportCard />

            <ExportView />

            <ObsidianVaultCard />
        </main>
    );
}
