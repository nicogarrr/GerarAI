'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect } from 'react';

import {
    writeCachedRecommendations,
    type CachedRecommendations,
} from '@/lib/research/recommendations-cache';

/**
 * Escritor de la copia guardada de /recomendaciones: no pinta nada. Guarda
 * el ranking fresco que le pasa la página (server) en memoria de la
 * pestaña, con su fecha, para que la vista de caché lo enseñe cuando el
 * motor no responda. Sin usuario no hay clave y no se escribe nada.
 *
 * Solo se monta tras una lectura CORRECTA y completa: un fallo o una
 * fuente caída nunca pisan el último ranking bueno (la página decide).
 */
export function RecommendationsCacheWriter({
    userId,
    snapshot,
}: {
    userId: string | null;
    snapshot: CachedRecommendations;
}) {
    const cache = usePrivateViewCache();
    useEffect(() => {
        if (userId) writeCachedRecommendations(cache, userId, snapshot);
    }, [cache, userId, snapshot]);
    return null;
}
