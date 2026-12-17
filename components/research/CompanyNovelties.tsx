'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useFormat, useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { safeHttpsUrl } from '@/lib/research/thesis-arguments';

export type NoveltyEvidence = 'confirmado' | 'reportado' | 'solo_reportado';

export interface NoveltyItem {
    id: number;
    titulo: string;
    fecha: string;
    evidencia: NoveltyEvidence;
    fuente: string;
    fuente_regulatoria?: boolean;
    url: string | null;
    n_publicadores: number;
}

export interface NoveltiesPayload {
    dias: number;
    total_historias: number;
    items: NoveltyItem[];
    parcial?: boolean;
    motivo_nd?: string;
}

const EVIDENCE_KEYS: Record<NoveltyEvidence, TranslationKey> = {
    confirmado: 'research.companyNovelties.evidenceConfirmed',
    reportado: 'research.companyNovelties.evidenceReported',
    solo_reportado: 'research.companyNovelties.evidenceSingle',
};

function isNoveltiesPayload(value: unknown): value is NoveltiesPayload {
    const v = value as NoveltiesPayload | null;
    return !!v && Array.isArray(v.items) && typeof v.dias === 'number';
}

/** Top novedades guardadas de las ultimas 2 semanas. Evidencia por regla del backend, sin LLM. */
export function CompanyNovelties({ ticker }: { ticker: string }) {
    const t = useT();
    const { formatDate } = useFormat();
    const [data, setData] = useState<NoveltiesPayload | null | 'error'>(null);
    useEffect(() => {
        let disposed = false;
        const controller = new AbortController();
        fetch(`/api/companies/${encodeURIComponent(ticker)}/novedades?days=14`, {
            cache: 'no-store', signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
        })
            .then((response) => (response.ok ? response.json() : null))
            .then((value) => { if (!disposed) setData(isNoveltiesPayload(value) ? value : 'error'); })
            .catch(() => { if (!disposed) setData('error'); });
        return () => { disposed = true; controller.abort(); };
    }, [ticker]);

    if (data === null) {
        // Esqueleto con la forma de la seccion: devolver null dejaba un
        // hueco que aparecia de golpe al llegar la respuesta y la ficha
        // parecia cargar a medias (mismo criterio que las secciones
        // diferidas de la ficha).
        return (
            <section aria-busy="true" aria-label={t('research.companyNovelties.title')} className="rounded-lg border border-gray-700 bg-gray-900/40 px-3 py-3 text-sm text-gray-300" data-testid="company-novelties-skeleton">
                <h2 className="font-medium text-gray-100">{t('research.companyNovelties.title')}</h2>
                <div aria-hidden="true" className="mt-2 space-y-2">
                    {[92, 78, 64].map((width) => (
                        <div className="h-4 animate-pulse rounded bg-gray-800" key={width} style={{ width: `${width}%` }} />
                    ))}
                </div>
            </section>
        );
    }
    return (
        <section aria-label={t('research.companyNovelties.title')} className="rounded-lg border border-gray-700 bg-gray-900/40 px-3 py-3 text-sm text-gray-300">
            <h2 className="font-medium text-gray-100">{t('research.companyNovelties.title')}</h2>
            {data === 'error' ? (
                <p className="mt-1 text-xs text-gray-400">{t('research.companyNovelties.unavailable')}</p>
            ) : data.items.length === 0 ? (
                <p className="mt-1 text-xs text-gray-400">{t('research.companyNovelties.none', { days: data.dias })}</p>
            ) : (
                <>
                    {/* Sin numerar: la seleccion es por evidencia, pero la
                        presentacion es cronologica; un 1..10 afirmaria un
                        ranking que la lista no sigue. */}
                    <ul className="mt-2 list-disc space-y-2 pl-5">
                        {data.items.map((item) => {
                            const link = safeHttpsUrl(item.url);
                            const evidence = Object.hasOwn(EVIDENCE_KEYS, item.evidencia) &&
                                (item.evidencia === 'confirmado' ? item.fuente_regulatoria === true :
                                    Number.isSafeInteger(item.n_publicadores) &&
                                    (item.evidencia === 'reportado' ? item.n_publicadores >= 2 : item.n_publicadores === 1))
                                ? item.evidencia : null;
                            return (
                                <li key={item.id}>
                                    {/* Titular y etiqueta de evidencia en un flex
                                        con gap: el `{' '}` + `ml-2` anterior
                                        dependía de que la etiqueta quedara en
                                        la misma línea; al romperse el titular
                                        la etiqueta se pegaba («…SECfuente
                                        regulatoria», «Chinareportado», vivo
                                        A11; mismo patrón que «…filingconfirmado»
                                        de la auditoría 6). El gap es
                                        estructural: no colapsa al partir. */}
                                    <span className="inline-flex max-w-full flex-wrap items-center gap-x-2 gap-y-1">
                                        <span className="text-gray-100">{item.titulo}</span>{' '}
                                        <span className="max-w-full whitespace-normal wrap-anywhere rounded border border-gray-600 px-1.5 py-0.5 text-xs text-gray-300" data-evidence={evidence ?? undefined}>
                                            {t(evidence ? EVIDENCE_KEYS[evidence] : 'research.companyNovelties.evidenceUnknown')}
                                        </span>
                                    </span>
                                    <p className="text-xs text-gray-500">
                                        {formatDate(item.fecha)} · {item.fuente}
                                        {link ? (
                                            <> · <a href={link} target="_blank" rel="noopener noreferrer" className="text-teal-400 underline">{t('research.companyNovelties.open')}</a></>
                                        ) : <> · {t('research.companyNovelties.noLink')}</>}
                                    </p>
                                </li>
                            );
                        })}
                    </ul>
                    {data.total_historias > data.items.length ? (
                        <p className="mt-2 text-xs text-gray-500">{t('research.companyNovelties.moreStories', { count: data.total_historias - data.items.length })}</p>
                    ) : null}
                    {data.parcial ? <p className="mt-1 text-xs text-gray-400">{t('research.companyNovelties.partial')}</p> : null}
                </>
            )}
            <p className="mt-2 text-xs text-gray-500">{t('research.companyNovelties.footer')}</p>
            <Link className="inline-flex min-h-11 items-center text-xs text-teal-300 underline" href={`/research/${encodeURIComponent(ticker)}?view=fuentes#noticias`}>
                {t('research.companyNovelties.archive')}
            </Link>
        </section>
    );
}
