'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect, useState, type ReactNode } from 'react';

import { RecommendationsRanking } from '@/components/research/RecommendationsRanking';
import { BackendOfflineAutoRetry } from '@/components/system/BackendOfflineAutoRetry';
import { StaleDataBanner } from '@/components/ui/stale-data-banner';
import { useFormat, useT } from '@/lib/i18n/client';
import { effectiveVerdict } from '@/lib/research/recommendations';
import {
    readCachedRecommendations,
    type CachedRecommendations,
} from '@/lib/research/recommendations-cache';

/**
 * Ranking guardado de /recomendaciones cuando el motor no responde o la
 * lectura vence su plazo: la última lectura buena, con su fecha y hora
 * visibles en el aviso compacto (StaleDataBanner), nunca una pantalla en
 * blanco ni un error genérico sin salida. Sin copia guardada se pinta
 * `fallback` (el DegradedState de siempre, con su reintento manual).
 *
 * En ambos casos BackendOfflineAutoRetry reintenta solo con espera
 * creciente (5/10/20/40 s, máximo 4) sin martillear el motor caído; si el
 * motor vuelve, el refresh trae el ranking fresco y esto se desmonta.
 */
export function RecommendationsCachedView({
    userId,
    fallback,
}: {
    userId: string | null;
    fallback: ReactNode;
}) {
    const t = useT();
    const f = useFormat();
    const [snapshot, setSnapshot] = useState<CachedRecommendations | null>(null);
    const [checked, setChecked] = useState(false);

    const cache = usePrivateViewCache();
    useEffect(() => {
        let mounted = true;
        queueMicrotask(() => {
            if (!mounted) return;
            setSnapshot(userId ? readCachedRecommendations(cache, userId) : null);
            setChecked(true);
        });
        return () => { mounted = false; };
    }, [cache, userId]);

    // Antes de leer memoria de la pestaña no se pinta nada: un parpadeo del
    // error cuando sí hay copia sería mentir sobre el estado.
    if (!checked) return null;

    if (!snapshot) {
        return (
            <>
                {fallback}
                <div className="mt-2">
                    <BackendOfflineAutoRetry />
                </div>
            </>
        );
    }

    const counts = {
        estudiar: snapshot.items.filter((r) => effectiveVerdict(r) === 'estudiar').length,
        vigilar: snapshot.items.filter((r) => effectiveVerdict(r) === 'vigilar').length,
        no_prioritaria: snapshot.items.filter((r) => effectiveVerdict(r) === 'no_prioritaria').length,
        sin_base: snapshot.items.filter((r) => effectiveVerdict(r) === 'sin_base').length,
    };

    return (
        <div className="mt-4" data-testid="recommendations-cached">
            <StaleDataBanner
                cachedAtText={t('ui.system.staleData', { time: f.formatUserDateTime(snapshot.fetchedAt) })}
                retryLabel={t('common.actions.retry')}
            />
            <div className="mt-2">
                <BackendOfflineAutoRetry />
            </div>
            <p className="mt-4 text-sm text-gray-400" data-testid="recommendations-summary">
                {counts.estudiar} {t('recommendations.page.summaryStudy')} · {counts.vigilar}{' '}
                {t('recommendations.page.summaryWatch')} · {counts.no_prioritaria}{' '}
                {t('recommendations.page.summaryLow')} · {counts.sin_base}{' '}
                {t('recommendations.page.summaryNoBase')}
            </p>
            <p className="mt-1 text-sm text-gray-400" data-testid="recommendations-universe-counts">
                {t('recommendations.page.cachedCounts', {
                    requested: snapshot.items.length + snapshot.missing.length,
                    returned: snapshot.items.length,
                    missing: snapshot.missing.length,
                })}
            </p>
            <RecommendationsRanking items={snapshot.items} origins={snapshot.origins} />
            {snapshot.missing.length > 0 ? (
                <p className="mt-4 text-sm text-gray-400">
                    {t('recommendations.page.missingTickers', { tickers: snapshot.missing.join(', ') })}
                </p>
            ) : null}
        </div>
    );
}
