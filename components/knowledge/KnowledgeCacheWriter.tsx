'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect } from 'react';

import { writeCachedKnowledgeLibrary, type CachedKnowledgeLibrary } from '@/lib/knowledge/knowledge-cache';

/**
 * Escritor de la copia guardada de /knowledge: no pinta nada. Guarda la
 * biblioteca fresca que le pasa la página (server) en memoria de la pestaña, con
 * su fecha, para que la vista de caché la enseñe cuando el motor no
 * responda. Sin usuario no hay clave y no se escribe nada.
 *
 * Solo se monta tras una lectura CORRECTA: un fallo nunca pisa el último
 * dato bueno, y una búsqueda o un filtro de principios no sobrescriben la
 * biblioteca entera (la página no lo monta en esos casos).
 */
export function KnowledgeCacheWriter({
    userId,
    snapshot,
}: {
    userId: string | null;
    snapshot: CachedKnowledgeLibrary;
}) {
    const cache = usePrivateViewCache();
    useEffect(() => {
        if (userId) writeCachedKnowledgeLibrary(cache, userId, snapshot);
    }, [cache, userId, snapshot]);
    return null;
}
