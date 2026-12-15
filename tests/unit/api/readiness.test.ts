// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

// La ruta lee FMP_BACKEND_URL al cargar el módulo (como en el runtime de Next):
// hay que fijarlo ANTES de importarla.
vi.hoisted(() => {
    process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

import { GET } from '@/app/api/readiness/route';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    fetchMock.mockReset();
    resetPublicProbeCacheForTests();
});

const upstream = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const CHECKS_OK = {
    database: 'ok',
    redis: 'ok',
    qdrant: 'ok',
    object_storage: 'ok',
    pool: 'ok',
    queues: 'ok',
    embeddings: 'ok',
    scheduler: 'ok',
    llm: 'ok',
};

// A13 H1: /health/ready (medición del pool, #7956) era inalcanzable desde
// fuera (middleware → /sign-in, 307). /api/readiness lo proxea en público,
// mismo patrón que /api/backend-status, reenviando status + checks tal cual.
describe('/api/readiness: proxy público de /health/ready', () => {
    it('motor listo: 200 con status ready y los nueve checks', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ status: 'ready', checks: CHECKS_OK });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(String(fetchMock.mock.calls[0][0])).toBe('http://backend:8000/health/ready');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('presión de pool: 200 con status degraded y el check de pool marcado', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', checks: { ...CHECKS_OK, pool: 'error:PoolTimeout' } }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.pool).toBe('error:PoolTimeout');
    });

    it('BD caída: reenvía el 503 del backend con el cuerpo intacto', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(503, { status: 'degraded', checks: { ...CHECKS_OK, database: 'error:OperationalError' } }),
        );
        const res = await GET();
        expect(res.status).toBe(503);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.database).toBe('error:OperationalError');
    });

    it('scheduler caído: degraded aunque el backend diga ready', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ready', checks: { ...CHECKS_OK, scheduler: 'error:heartbeat_stale_queue_watchdog' } }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.scheduler).toBe('error:heartbeat_stale_queue_watchdog');
    });

    it('backend sin red: 503 {status: unavailable, checks: {}}', async () => {
        fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({ status: 'unavailable', checks: {} });
    });

    it('backend con cuerpo ajeno al contrato: 502 {status: unavailable, checks: {}}', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { foo: 1 }));
        const res = await GET();
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ status: 'unavailable', checks: {} });
    });

    it('lista blanca: campos extra y valores con detalle nunca se exponen', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, {
                status: 'degraded',
                version: 'main-abc',
                internal_url: 'http://backend:8000',
                checks: { ...CHECKS_OK, database: 'error:postgres://user:pass@host/db', extra: 'ok' },
            }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({
            status: 'degraded',
            checks: { ...CHECKS_OK, database: 'error:unknown' },
        });
    });

    it('A15: backend que dice ready con un check caído sale degraded, nunca ready', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ready', checks: { ...CHECKS_OK, object_storage: 'error:URLError' } }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.object_storage).toBe('error:URLError');
    });

    it('A15: check ausente también degrada (no se afirma ready sin evidencia)', async () => {
        const { pool: _pool, ...sinPool } = CHECKS_OK;
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: sinPool }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect((await res.json()).status).toBe('degraded');
    });

    it.each(['degraded:quota', 'degraded:quota_unverified'])(
        'conserva el estado de cuota explícito %s del LLM sin decir que el motor no responde',
        async (llm) => {
            fetchMock.mockResolvedValueOnce(upstream(200, { status: 'degraded', checks: { ...CHECKS_OK, llm } }));
            const res = await GET();
            expect(res.status).toBe(200);
            expect(await res.json()).toEqual({ status: 'degraded', checks: { ...CHECKS_OK, llm } });
        },
    );

    it('no acepta estados de cuota nuevos ni los aplica a otros componentes', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, {
            status: 'degraded', checks: { ...CHECKS_OK, llm: 'degraded:not_on_allowlist', redis: 'degraded:quota' },
        }));
        const res = await GET();
        expect(await res.json()).toEqual({
            status: 'degraded', checks: { ...CHECKS_OK, llm: 'error:unknown', redis: 'error:unknown' },
        });
    });

    it('anti-amplificación A14: peticiones repetidas en 5 s no re-sondean el backend', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK }));
        const [a, b] = await Promise.all([GET(), GET()]);
        const c = await GET();
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(await a.json()).toEqual({ status: 'ready', checks: CHECKS_OK });
        expect(await b.json()).toEqual({ status: 'ready', checks: CHECKS_OK });
        expect(await c.json()).toEqual({ status: 'ready', checks: CHECKS_OK });
    });
});
