import type { TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';
import type { HomeAlerts, HomeAlertRule } from '@/lib/home/read-section';

export type CachedAlerts = { data: HomeAlerts; fetchedAt: string };

const keyFor = (userId: string) => `gerarai:home-alerts:${userId}`;

/**
 * Últimas alertas buenas de «Alertas», por usuario. Espejo de
 * lib/home/portfolio-cache.ts y lib/home/watchlist-cache.ts: cuando el motor
 * cae, el inicio enseña este dato con su fecha («Guardado de …») en vez de
 * dejar la sección vacía; un fallo nunca pisa el último dato bueno (la
 * escritura solo va tras un fetch OK, en use-home-sections). La caché no
 * afirma nada sobre disparos nuevos: es la última foto, con su fecha.
 */
export function readCachedAlerts(userId: string): CachedAlerts | null {
    try {
        const raw = window.localStorage.getItem(keyFor(userId));
        if (!raw) return null;
        const parsed = JSON.parse(raw) as CachedAlerts;
        // Forma mínima exigible: sin dato ni fecha, no se usa.
        if (!parsed || typeof parsed !== 'object' || !parsed.data || typeof parsed.fetchedAt !== 'string') return null;
        if (!Number.isFinite(Date.parse(parsed.fetchedAt))) return null;
        const data = parsed.data;
        if (!Array.isArray(data.rules) || !Array.isArray(data.triggered)) return null;
        const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value);
        const text = (value: unknown) => typeof value === 'string';
        for (const rule of data.rules as HomeAlertRule[]) {
            if (!rule || typeof rule !== 'object' || !text(rule._id) || !text(rule.symbol) || !text(rule.type)) return null;
            if (!rule.condition || typeof rule.condition !== 'object') return null;
        }
        if (data.total !== undefined && (!finite(data.total) || data.total < data.rules.length)) return null;
        for (const item of data.triggered as TriggeredAlertDelivery[]) {
            if (!item || typeof item !== 'object' || !finite(item.id)) return null;
            if (![item.title, item.message, item.severity, item.alert_type, item.createdAt].every(text)) return null;
        }
        return parsed;
    } catch {
        // localStorage lleno/corrupto o modo privado: sin caché, fetch normal.
        return null;
    }
}

export function writeCachedAlerts(userId: string, data: HomeAlerts): void {
    try {
        const entry: CachedAlerts = { data, fetchedAt: new Date().toISOString() };
        window.localStorage.setItem(keyFor(userId), JSON.stringify(entry));
    } catch {
        // Sin espacio o sin storage: no pasa nada, la próxima carga irá a red.
    }
}
