import { cachedFetch } from '@/lib/cache/memoryTTL';
import { researchRequest } from '@/lib/research/client';
import { parseOpenAlertsCount, type OpenAlertsCount } from '@/lib/alerts/badge';

/**
 * Única lectura servidor del conteo canónico de alertas abiertas
 * (GET /api/alerts/open-count del motor), compartida por la campana
 * (/api/alerts/badge) e Inicio (/api/home/alerts): misma clave de
 * caché corta por usuario (15 s, single-flight), así ambas
 * superficies numeran el mismo dato y no dos proyecciones distintas.
 * La bandeja publica el mismo desglose desde su página. Sin dato
 * válido devuelve null: ninguna superficie afirma un 0 inventado.
 * Al actuar sobre una alerta o regla, la invalidación por prefijo de
 * alerts.actions tira también esta clave.
 */
export function getOpenAlertsCount(userId: string): Promise<OpenAlertsCount | null> {
    return cachedFetch(
        `alerts:user:${userId}:open-count`,
        async () => parseOpenAlertsCount(
            await researchRequest<unknown>('/api/alerts/open-count'),
        ),
        15,
    );
}
