import type { Metadata } from 'next';
import Link from 'next/link';

import { getLocale, getT } from '@/lib/i18n/server';
import { conceptsFor } from '../conceptos/concepts-i18n';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { InfoTip } from '@/components/ui/info-tip';
import KnowledgeHubTabs from '@/components/knowledge/KnowledgeHubTabs';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('investors.learn.metaTitle', 'investors.learn.description');
}

export default async function AprenderPage() {
    const t = await getT();
    // Canales y Vídeos se retiraron (Nico, 2026-12-13): canales era una
    // lista estática sin uso y vídeos salía vacío en 34 de 37 inversores
    // (solo 3 tienen canal confirmado). Las rutas viejas redirigen
    // (next.config.ts); Aprender queda con Conceptos.
    // Aprender era una sola tarjeta y el resto de la pantalla vacío:
    // se muestran los primeros conceptos reales, enlazados, y el salto
    // al índice completo. Nada de secciones inventadas.
    const concepts = conceptsFor(await getLocale()).slice(0, 6);
    return (
        <main className="mx-auto flex w-full min-w-0 max-w-5xl flex-col gap-6 overflow-x-clip" id="content" tabIndex={-1}>
            <KnowledgeHubTabs />
            {/* La pestaña activa ya dice «Aprender»: repetirlo como título
                visible era el título duplicado. El h1 queda para lectores
                de pantalla y la explicación va junto a Conceptos. */}
            <h1 className="sr-only">{t('investors.learn.title')}</h1>
            <section aria-labelledby="aprender-conceptos">
                <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100" id="aprender-conceptos">
                    {t('investors.learn.concepts')}<InfoTip label={t('investors.learn.title')}><p>{t('investors.learn.description')}</p></InfoTip>
                </h2>
                <p className="mt-1 text-sm text-gray-400">{t('investors.learn.conceptsText')}</p>
                <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                    {concepts.map((concept) => (
                        <li key={concept.slug}>
                            <Link
                                className="flex h-full flex-col gap-1 rounded-2xl border border-gray-800 bg-surface-1 p-6 transition-colors hover:border-gray-700"
                                href={`/inversores/conceptos/${concept.slug}`}
                            >
                                <span className="text-base font-medium text-gray-100">{concept.title}</span>
                                <span className="text-sm text-gray-400">{concept.summary}</span>
                            </Link>
                        </li>
                    ))}
                </ul>
                <Link
                    className="mt-4 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                    href="/inversores/conceptos"
                >
                    {t('investors.learn.seeAllConcepts')}
                </Link>
            </section>
        </main>
    );
}
