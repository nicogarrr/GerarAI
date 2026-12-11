import type { HomeWatchlistPreview } from '@/lib/actions/home-overview.actions';

export type CachedWatchlist = { preview: HomeWatchlistPreview; fetchedAt: string };

const keyFor = (userId: string) => `gerarai:home-watchlist:${userId}`;

/**
 * Última vista previa buena de «Últimas añadidas», por usuario. Espejo de
 * lib/home/portfolio-cache.ts: cuando el servidor cae, el inicio enseña este
 * dato con su fecha («Guardado de …») en vez de dejar la sección vacía; un
 * fallo nunca pisa el último dato bueno (la escritura solo va tras un fetch
 * OK, en PersonalizedOverview).
 */
export function readCachedWatchlist(userId: string): CachedWatchlist | null {
    try {
        const raw = window.localStorage.getItem(keyFor(userId));
        if (!raw) return null;
        const parsed = JSON.parse(raw) as CachedWatchlist;
        // Forma mínima exigible: sin vista previa ni fecha, no se usa.
        if (!parsed || typeof parsed !== 'object' || !parsed.preview || typeof parsed.fetchedAt !== 'string') return null;
        if (!Number.isFinite(Date.parse(parsed.fetchedAt))) return null;
        const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value);
        const preview = parsed.preview;
        if (typeof preview.unavailable !== 'boolean' || !finite(preview.total) || !Array.isArray(preview.items)) return null;
        for (const item of preview.items) {
            if (!item || typeof item !== 'object' || typeof item.symbol !== 'string' || !item.symbol.trim()) return null;
            if (item.price !== null && item.price !== undefined && !finite(item.price)) return null;
            if (item.changePercent !== null && item.changePercent !== undefined && !finite(item.changePercent)) return null;
        }
        return parsed;
    } catch {
        // localStorage lleno/corrupto o modo privado: sin caché, fetch normal.
        return null;
    }
}

export function writeCachedWatchlist(userId: string, preview: HomeWatchlistPreview): void {
    try {
        const entry: CachedWatchlist = { preview, fetchedAt: new Date().toISOString() };
        window.localStorage.setItem(keyFor(userId), JSON.stringify(entry));
    } catch {
        // Sin espacio o sin storage: no pasa nada, la próxima carga irá a red.
    }
}
