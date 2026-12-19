// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

// La ruta lee FMP_BACKEND_URL al cargar el módulo (como en el runtime de Next):
// hay que fijarlo ANTES de importarla.
vi.hoisted(() => {
    process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

const authCheckMock = vi.hoisted(() => vi.fn(async (): Promise<'ok' | 'error:config' | 'error:runtime' | 'error:timeout'> => 'ok'));
vi.mock('@/lib/system/auth-status', () => ({
    authRuntimeCheck: authCheckMock,
}));
vi.mock('@/lib/config/brand', () => ({ APP_BUILD_SHA_SHORT: 'abcd1234' }));

import { GET } from '@/app/api/readiness/route';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    fetchMock.mockReset();
    authCheckMock.mockReset();
    authCheckMock.mockResolvedValue('ok');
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
    schema: 'ok',
};

// checks que añade el frontend: puerta runtime + mismo build que el backend.
const CHECKS_PUBLICOS_OK = { ...CHECKS_OK, auth: 'ok', version: 'ok' };
const VERSION_OK = 'main-abcd1234';

// A13 H1: /health/ready (medición del pool, #7956) era inalcanzable desde
// fuera (middleware → /sign-in, 307). /api/readiness lo proxea en público,
// mismo patrón que /api/backend-status, reenviando status + checks tal cual.
describe('/api/readiness: proxy público de /health/ready', () => {
    it('motor listo y puerta viva: 200 ready con checks de motor, auth y version', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK, version: VERSION_OK }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ status: 'ready', impact: 'none', checks: CHECKS_PUBLICOS_OK });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(String(fetchMock.mock.calls[0][0])).toBe('http://backend:8000/health/ready');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('presión de pool: 200 con status degraded y el check de pool marcado', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', checks: { ...CHECKS_OK, pool: 'error:PoolTimeout' }, version: VERSION_OK }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.impact).toBe('service');
        expect(body.checks.pool).toBe('error:PoolTimeout');
    });

    it('BD caída: reenvía el 503 del backend con el cuerpo intacto', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(503, { status: 'degraded', checks: { ...CHECKS_OK, database: 'error:OperationalError' }, version: VERSION_OK }),
        );
        const res = await GET();
        expect(res.status).toBe(503);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.impact).toBe('service');
        expect(body.checks.database).toBe('error:OperationalError');
    });

    it('scheduler caído: degraded aunque el backend diga ready', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ready', checks: { ...CHECKS_OK, scheduler: 'error:heartbeat_stale_queue_watchdog' }, version: VERSION_OK }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.scheduler).toBe('error:heartbeat_stale_queue_watchdog');
    });

    it('backend sin red: 503 unavailable pero dice si la puerta vive', async () => {
        fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({ status: 'unavailable', impact: 'outage', checks: { auth: 'ok' } });
    });

    it('backend con cuerpo ajeno al contrato: 502 unavailable con auth', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { foo: 1 }));
        const res = await GET();
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ status: 'unavailable', impact: 'outage', checks: { auth: 'ok' } });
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
            impact: 'service',
            // version 'main-abc' no es un build válido: unknown, y
            // nunca se expone la cadena cruda del backend.
            checks: { ...CHECKS_OK, database: 'error:unknown', auth: 'ok', version: 'error:unknown' },
        });
    });

    it('A15: backend que dice ready con un check caído sale degraded, nunca ready', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ready', checks: { ...CHECKS_OK, object_storage: 'error:URLError' }, version: VERSION_OK }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.object_storage).toBe('error:URLError');
    });

    it('A15: check ausente también degrada (no se afirma ready sin evidencia)', async () => {
        const { pool: _pool, ...sinPool } = CHECKS_OK;
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: sinPool, version: VERSION_OK }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect((await res.json()).status).toBe('degraded');
    });

    it.each(['degraded:quota', 'degraded:quota_unverified'])(
        'conserva el estado de cuota explícito %s del LLM sin decir que el motor no responde',
        async (llm) => {
            fetchMock.mockResolvedValueOnce(upstream(200, { status: 'degraded', checks: { ...CHECKS_OK, llm }, version: VERSION_OK }));
            const res = await GET();
            expect(res.status).toBe(200);
            expect(await res.json()).toEqual({ status: 'degraded', impact: 'provider', checks: { ...CHECKS_PUBLICOS_OK, llm } });
        },
    );

    it('no acepta estados de cuota nuevos ni los aplica a otros componentes', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, {
            status: 'degraded', checks: { ...CHECKS_OK, llm: 'degraded:not_on_allowlist', redis: 'degraded:quota' }, version: VERSION_OK,
        }));
        const res = await GET();
        expect(await res.json()).toEqual({
            status: 'degraded', impact: 'service',
            checks: { ...CHECKS_PUBLICOS_OK, llm: 'error:unknown', redis: 'error:unknown' },
        });
    });

    it('puerta caída con motor sano: 503 degraded, nunca ready verde (15-dic)', async () => {
        authCheckMock.mockResolvedValue('error:runtime');
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK, version: VERSION_OK }));
        const res = await GET();
        expect(res.status).toBe(503);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.auth).toBe('error:runtime');
        expect(body.checks.database).toBe('ok');
    });

    it('frontend y backend en builds distintos: degraded sin tirar el código', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK, version: 'main-99999999' }));
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.version).toBe('error:mismatch');
    });

    it('schema fuera de head degrada aunque el backend diga ready', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, {
            status: 'ready',
            checks: { ...CHECKS_OK, schema: 'error:alembic_not_head' },
            version: VERSION_OK,
        }));
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.checks.schema).toBe('error:alembic_not_head');
    });

    // La cuota de IA no se mezcla con una degradación propia: con pool
    // también degradado el impacto ya es del servicio, y un error de
    // configuración de la IA nunca consta como proveedor.
    it.each([
        [{ llm: 'degraded:quota', pool: 'error:PoolTimeout' }, 'service'],
        [{ llm: 'error:gemini_api_key_not_configured' }, 'service'],
    ])('impacto con %o es %s sin cambiar el código HTTP', async (overrides, impact) => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', checks: { ...CHECKS_OK, ...overrides }, version: VERSION_OK }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        expect((await res.json()).impact).toBe(impact);
    });

    it('anti-amplificación A14: peticiones repetidas en 5 s no re-sondean el backend', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ready', checks: CHECKS_OK, version: VERSION_OK }));
        const [a, b] = await Promise.all([GET(), GET()]);
        const c = await GET();
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(await a.json()).toEqual({ status: 'ready', impact: 'none', checks: CHECKS_PUBLICOS_OK });
        expect(await b.json()).toEqual({ status: 'ready', impact: 'none', checks: CHECKS_PUBLICOS_OK });
        expect(await c.json()).toEqual({ status: 'ready', impact: 'none', checks: CHECKS_PUBLICOS_OK });
    });
});
