import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { resetBackendStatusHistoryForTests } from '@/lib/system/backend-status-history';
import { getBackendStatusProbe, resetBackendStatusStabilityForTests } from '@/lib/system/backend-status-probe';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

/**
 * /estado fiel a fallos (14-dic-2026): la pagina decia «Operativo: todo
 * responde» con tareas programadas «Sin comprobar», IA operativa con la
 * cuota del Cerebro agotada, noticias paradas desde el 12-dic,
 * notificaciones desde el 11-dic y proveedores con limites. El agregado
 * solo puede decir ok si TODOS los componentes constan ok.
 */

const FRESH = '2026-12-14T19:00:00+00:00';

function health(overrides: Record<string, unknown> = {}) {
    return {
        status: 'ok',
        database: 'ok',
        schema: [],
        scheduler: { enabled: false, running: true, external: true, last_run_at: FRESH },
        freshness: {
            scheduler: { state: 'ok', last_run_at: FRESH },
            news: { state: 'ok', last_run_at: FRESH },
            notifications: { state: 'ok', last_run_at: FRESH },
        },
        providers: { state: 'ok' },
        version: 'main-abc1234',
        ...overrides,
    };
}

function readiness(overrides: Record<string, string> = {}) {
    return {
        status: 'ready',
        checks: {
            database: 'ok',
            redis: 'ok',
            qdrant: 'ok',
            object_storage: 'ok',
            pool: 'ok',
            queues: 'ok',
            embeddings: 'ok',
            scheduler: 'ok',
            llm: 'ok',
            schema: 'ok',
            ...overrides,
        },
    };
}

function mockBackend(healthBody: unknown, readinessBody: unknown, readinessStatus = 200) {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
        status: String(url).endsWith('/health/ready') ? readinessStatus : 200,
        json: async () => (String(url).endsWith('/health/ready') ? readinessBody : healthBody),
    })));
}

beforeEach(() => {
    resetPublicProbeCacheForTests();
    resetBackendStatusHistoryForTests();
    resetBackendStatusStabilityForTests();
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('sonda de estado publico', () => {
    it('ok solo cuando todo consta ok, con frescura propagada', async () => {
        mockBackend(health(), readiness());
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(200);
        expect(body.status).toBe('ok');
        expect(body.impact).toBe('none');
        expect((body.components as Record<string, string>).auth).toBe('ok');
        expect(body.freshness).toEqual({
            scheduler: { lastRunAt: FRESH },
            news: { lastRunAt: FRESH },
            notifications: { lastRunAt: FRESH },
        });
    });

    it('tareas sin comprobar degradan el agregado (no «todo responde»)', async () => {
        mockBackend(
            health({
                scheduler: { enabled: false, running: null, external: true },
                freshness: {
                    scheduler: { state: 'unknown', last_run_at: null },
                    news: { state: 'ok', last_run_at: FRESH },
                    notifications: { state: 'ok', last_run_at: FRESH },
                },
            }),
            readiness({ scheduler: 'error:heartbeat_missing_queue_watchdog' }),
        );
        const { body } = await getBackendStatusProbe();
        expect(body.status).toBe('degraded');
        expect((body.components as Record<string, string>).scheduler).toBe('degraded');
    });

    it('login con configuración no confiable degrada el agregado (auth)', async () => {
        // Producción sin www en orígenes de confianza: todo lo demás ok,
        // pero /estado no puede decir operativo con el acceso roto.
        vi.stubEnv('NODE_ENV', 'production');
        vi.stubEnv('NEXT_PUBLIC_SITE_URL', 'https://gerarai.es');
        vi.stubEnv('BETTER_AUTH_URL', 'https://gerarai.es');
        vi.stubEnv('SITE_TRUSTED_HOSTS', '');
        vi.stubEnv('BETTER_AUTH_SECRET', 'x'.repeat(40));
        try {
            mockBackend(health(), readiness());
            const { body } = await getBackendStatusProbe();
            expect(body.status).toBe('degraded');
            expect(body.reason).toBe('auth');
            expect((body.components as Record<string, string>).auth).toBe('degraded');
        } finally {
            vi.unstubAllEnvs();
        }
    });

    it('cuota IA agotada degrada la IA aunque la config sea perfecta', async () => {
        mockBackend(health(), readiness({ llm: 'degraded:quota' }));
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(200);
        expect(body.status).toBe('degraded');
        // Limitación de proveedor externo, no degradación del servicio.
        expect(body.impact).toBe('provider');
        expect((body.components as Record<string, string>).llm).toBe('degraded');
    });

    // La separación proveedor/servicio no reclasifica lo que no consta:
    // IA degradada por configuración, o cuota acompañada de un
    // componente propio degradado, es impacto del servicio.
    it.each([
        [{ llm: 'error:gemini_api_key_not_configured' }, 'service'],
        [{ llm: 'degraded:quota', redis: 'error:down' }, 'service'],
        [{ llm: 'degraded:quota_unverified' }, 'provider'],
    ])('impacto con readiness %o es %s', async (overrides, impact) => {
        mockBackend(health(), readiness(overrides));
        const { body } = await getBackendStatusProbe();
        expect(body.status).toBe('degraded');
        expect(body.impact).toBe(impact);
    });

    it('proveedores con límites solos constan como proveedor; sin señal, servicio', async () => {
        mockBackend(health({ providers: { state: 'degraded' } }), readiness());
        expect((await getBackendStatusProbe()).body.impact).toBe('provider');
        resetPublicProbeCacheForTests();
        resetBackendStatusStabilityForTests();
        mockBackend(health({ providers: { state: 'unknown' } }), readiness());
        expect((await getBackendStatusProbe()).body.impact).toBe('service');
    });

    it('noticias viejas y notificaciones sin latido degradan con su fecha', async () => {
        mockBackend(
            health({
                freshness: {
                    scheduler: { state: 'ok', last_run_at: FRESH },
                    news: { state: 'stale', last_run_at: '2026-12-12T10:00:00+00:00' },
                    notifications: { state: 'unknown', last_run_at: null },
                },
            }),
            readiness(),
        );
        const { body } = await getBackendStatusProbe();
        expect(body.status).toBe('degraded');
        const components = body.components as Record<string, string>;
        expect(components.news).toBe('degraded');
        expect(components.notifications).toBe('unknown');
        expect((body.freshness as Record<string, { lastRunAt: string | null }>).news.lastRunAt)
            .toBe('2026-12-12T10:00:00+00:00');
    });

    it('proveedores con limites degradan; sin senal tambien', async () => {
        mockBackend(health({ providers: { state: 'degraded' } }), readiness());
        let { body } = await getBackendStatusProbe();
        expect(body.status).toBe('degraded');
        expect((body.components as Record<string, string>).providers).toBe('degraded');

        // Escenario independiente, no un cambio de estado en el tiempo:
        // sin resetear la histéresis, el segundo sondeo quedaría en
        // espera de confirmación y publicaría el componente anterior.
        resetPublicProbeCacheForTests();
        resetBackendStatusStabilityForTests();
        mockBackend(health({ providers: { state: 'unknown' } }), readiness());
        ({ body } = await getBackendStatusProbe());
        expect(body.status).toBe('degraded');
        expect((body.components as Record<string, string>).providers).toBe('unknown');
    });

    it('proveedores degradados nombran proveedor y motivo, con lista blanca', async () => {
        mockBackend(health({
            providers: {
                state: 'degraded',
                affected: [
                    { key: 'yahoo_finance', name: 'lo que sea', reason: 'rate_limited' },
                    { key: 'sec_edgar', name: 'SEC EDGAR', reason: 'circuit_open' },
                    { key: 'inventado', name: 'Inventado', reason: 'rate_limited' },
                    { key: 'stooq', name: 'Stooq', reason: 'ttl:3600' },
                ],
            },
        }), readiness());
        const { body } = await getBackendStatusProbe();
        expect(body.providerIssues).toEqual([
            { key: 'yahoo_finance', name: 'Yahoo Finance', reason: 'rate_limited' },
            { key: 'sec_edgar', name: 'SEC EDGAR', reason: 'circuit_open' },
        ]);
    });

    it('readiness 503 por cuota IA degrada, no alterna a caido', async () => {
        mockBackend(health(), { ...readiness({ llm: 'degraded:quota' }), status: 'not_ready' }, 503);
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(200);
        expect(body.status).toBe('degraded');
        expect((body.components as Record<string, string>).llm).toBe('degraded');
    });

    it('readiness 503 con BD caida si es caido', async () => {
        mockBackend(health(), { ...readiness({ database: 'error:down' }), status: 'not_ready' }, 503);
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(503);
        expect(body.status).toBe('down');
        expect(body.impact).toBe('outage');
    });

    it('health caido pero readiness ok: degradado con componentes de readiness, no motor caido 1/15', async () => {
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            if (String(url).endsWith('/health/ready')) {
                return { status: 200, json: async () => readiness() };
            }
            throw new Error('timeout');
        }));
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(200);
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('health');
        const components = body.components as Record<string, string>;
        expect(components.engine).toBe('degraded');
        expect(components.database).toBe('ok');
        expect(components.redis).toBe('ok');
        expect(components.llm).toBe('ok');
        // Lo que solo health observa sigue sin comprobar, no inventado.
        expect(components.news).toBe('unknown');
    });

    it('health y readiness caidos: motor caido con internos sin comprobar', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('down'); }));
        const { status, body } = await getBackendStatusProbe();
        expect(status).toBe(503);
        expect(body.status).toBe('down');
        const components = body.components as Record<string, string>;
        expect(components.engine).toBe('down');
        expect(components.database).toBe('unknown');
    });

    it('backend anterior sin frescura no sale operativo por omision', async () => {
        const legacy = health();
        delete (legacy as Record<string, unknown>).freshness;
        delete (legacy as Record<string, unknown>).providers;
        mockBackend(legacy, readiness());
        const { body } = await getBackendStatusProbe();
        expect(body.status).toBe('degraded');
    });

    it('componente degradado que alterna no hace aparecer/desaparecer la banda', async () => {
        // providers -> solo-IA -> providers en sondeos seguidos: antes
        // cada sondeo publicaba su componente y la banda (que suprime
        // el solo-IA) parpadeaba. Ahora el cambio se confirma con dos
        // sondeos que abarquen 30 s y el since es el primer degradado.
        vi.useFakeTimers();
        try {
            const t0 = Date.parse('2026-12-17T18:00:00Z');
            const probeAt = async (offsetMs: number, healthBody: unknown, readinessBody: unknown) => {
                vi.setSystemTime(t0 + offsetMs);
                resetPublicProbeCacheForTests();
                mockBackend(healthBody, readinessBody);
                return (await getBackendStatusProbe()).body;
            };
            const providersDown = health({ providers: { state: 'degraded' } });
            expect((await probeAt(0, health(), readiness())).status).toBe('ok');
            expect((await probeAt(15_000, providersDown, readiness())).status).toBe('ok');
            expect((await probeAt(30_000, health(), readiness({ llm: 'degraded:quota' }))).status).toBe('ok');
            expect((await probeAt(45_000, providersDown, readiness())).status).toBe('ok');
            const confirmed = await probeAt(75_000, providersDown, readiness());
            expect(confirmed.status).toBe('degraded');
            expect(confirmed.reason).toBe('providers');
            expect(confirmed.since).toBe(new Date(t0 + 15_000).toISOString());
        } finally {
            vi.useRealTimers();
        }
    });
});
