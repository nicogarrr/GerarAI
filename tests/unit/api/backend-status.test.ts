// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

// La ruta lee FMP_BACKEND_URL al cargar el módulo (como en el runtime de Next):
// hay que fijarlo ANTES de importarla.
vi.hoisted(() => {
    process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

import { GET } from '@/app/api/backend-status/route';
import { resetBackendStatusHistoryForTests } from '@/lib/system/backend-status-history';
import { getBackendStatus, getBackendStatusSnapshot, getServiceStatus, resetBackendStatusStabilityForTests, type ServiceComponents } from '@/lib/system/backend-status-probe';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    fetchMock.mockReset();
    resetPublicProbeCacheForTests();
    resetBackendStatusHistoryForTests();
    resetBackendStatusStabilityForTests();
});

const upstream = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const ALL_CHECKS_OK = {
    database: 'ok',
    redis: 'ok',
    qdrant: 'ok',
    object_storage: 'ok',
    pool: 'ok',
    queues: 'ok',
    embeddings: 'ok',
    llm: 'ok',
    scheduler: 'ok',
    schema: 'ok',
};

const ALL_COMPONENTS_OK = {
    web: 'ok',
    auth: 'ok',
    engine: 'ok',
    database: 'ok',
    schema: 'ok',
    scheduler: 'ok',
    redis: 'ok',
    search: 'ok',
    storage: 'ok',
    pool: 'ok',
    queues: 'ok',
    news: 'ok',
    notifications: 'ok',
    providers: 'ok',
    embeddings: 'ok',
    llm: 'ok',
} satisfies ServiceComponents;

// Horas distintas: un cruce de latidos entre componentes también debe fallar.
const FRESHNESS = {
    scheduler: { state: 'ok', last_run_at: '2026-12-14T19:00:00Z' },
    news: { state: 'ok', last_run_at: '2026-12-14T18:55:00Z' },
    notifications: { state: 'ok', last_run_at: '2026-12-14T18:59:00Z' },
};
const EXPECTED_FRESHNESS = {
    scheduler: { lastRunAt: FRESHNESS.scheduler.last_run_at },
    news: { lastRunAt: FRESHNESS.news.last_run_at },
    notifications: { lastRunAt: FRESHNESS.notifications.last_run_at },
};

/** La sonda cruza health + readiness en paralelo: dos fetch por ventana. */
function mockProbe(health: Response | Error, readiness: Response | Error) {
    for (const result of [health, readiness]) {
        if (result instanceof Error) fetchMock.mockRejectedValueOnce(result);
        else fetchMock.mockResolvedValueOnce(result);
    }
}

const healthOk = (extra: Record<string, unknown> = {}) =>
    upstream(200, {
        status: 'ok', database: 'ok', version: 'main-22db97ba', schema: [],
        freshness: FRESHNESS, providers: { state: 'ok' }, ...extra,
    });
const readinessOk = (checks: Record<string, string> = ALL_CHECKS_OK, status = 200) =>
    upstream(status, { status: status === 200 && Object.values(checks).every((v) => v === 'ok') ? 'ready' : 'degraded', checks });

// Estado por componente (2026-12-14): /estado decía «Operativo» con el
// backend devolviendo 502 en rutas reales porque solo miraba health
// (SELECT 1 + esquema). Ahora health + readiness deciden juntos y el
// cuerpo lleva el estado de cada componente.
describe('/api/backend-status: estado por componente', () => {
    it('todo ok: {status: ok, version, components todos ok} y sondea health+readiness', async () => {
        mockProbe(healthOk(), readinessOk());
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({
            status: 'ok',
            impact: 'none',
            version: 'main-22db97ba',
            components: ALL_COMPONENTS_OK,
            freshness: EXPECTED_FRESHNESS,
            // El detalle de proveedores forma parte del contrato aunque
            // no haya ninguno afectado: la banda y /estado lo leen del
            // mismo cuerpo y no deben distinguir «sin detalle» de
            // «detalle vacío» según la rama de la sonda.
            providerIssues: [],
        });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(String(fetchMock.mock.calls[0][0])).toBe('http://backend:8000/api/health');
        expect(String(fetchMock.mock.calls[1][0])).toBe('http://backend:8000/health/ready');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('health ok pero Redis caído en readiness: degraded, no operativo', async () => {
        mockProbe(healthOk(), readinessOk({ ...ALL_CHECKS_OK, redis: 'error:ConnectionError' }));
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('redis');
        expect(body.components).toEqual({ ...ALL_COMPONENTS_OK, redis: 'degraded' });
        // Desde cuándo consta el degradado, para la banda global: el
        // mismo instante que /estado pinta desde el historial.
        expect(body.since).toEqual(expect.any(String));
        expect(Number.isNaN(Date.parse(body.since))).toBe(false);
    });

    it('health ok pero readiness inalcanzable: degraded (no saber no es operativo)', async () => {
        mockProbe(healthOk(), new Error('ECONNREFUSED'));
        const res = await GET();
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('readiness');
        expect(body.components.engine).toBe('ok');
        expect(body.components.database).toBe('ok');
        expect(body.components.redis).toBe('unknown');
    });

    // Readiness responde 503 también cuando solo falla la IA (cuota o
    // configuración): eso degrada el servicio, no lo tumba. Antes este
    // caso se leía como caída y el agregado alternaba Caído/Degradado
    // según la sonda que tocara, con el resto del servicio en pie.
    it('readiness 503 solo por LLM: degraded con HTTP 200, no caída', async () => {
        mockProbe(healthOk(), readinessOk({ ...ALL_CHECKS_OK, llm: 'error:ConfigError' }, 503));
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('llm');
        expect(body.components.llm).toBe('degraded');
        expect(body.since).toEqual(expect.any(String));
    });

    it('readiness 503 por la base de datos (dependencia dura): down con HTTP 503', async () => {
        mockProbe(healthOk(), readinessOk({ ...ALL_CHECKS_OK, database: 'error:OperationalError' }, 503));
        const res = await GET();
        expect(res.status).toBe(503);
        const body = await res.json();
        expect(body.status).toBe('down');
        expect(body.reason).toBe('database');
        expect(body.components.database).toBe('degraded');
        expect(body.since).toEqual(expect.any(String));
    });

    it('un check que falta en readiness cuenta como no-ok', async () => {
        const { queues: _omitido, ...sinQueues } = ALL_CHECKS_OK;
        mockProbe(healthOk(), readinessOk(sinQueues));
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.components.queues).toBe('degraded');
    });

    it('backend 502 (proxy sin contenedor): down y componentes internos unknown, no fingidos', async () => {
        mockProbe(upstream(502, { detail: 'Bad Gateway' }), upstream(502, {}));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({
            status: 'down',
            impact: 'outage',
            since: expect.any(String),
            reason: 'unreachable',
            components: {
                web: 'ok',
                auth: 'ok',
                engine: 'down',
                database: 'unknown',
                schema: 'unknown',
                scheduler: 'unknown',
                redis: 'unknown',
                search: 'unknown',
                storage: 'unknown',
                pool: 'unknown',
                queues: 'unknown',
                news: 'unknown',
                notifications: 'unknown',
                providers: 'unknown',
                embeddings: 'unknown',
                llm: 'unknown',
            },
        });
    });

    it('propaga el techo por consulta efectivo si es un entero plausible (A15)', async () => {
        mockProbe(healthOk({ statement_timeout_ms: 60000 }), readinessOk());
        const body = await (await GET()).json();
        expect(body.statement_timeout_ms).toBe(60000);
    });

    it('techo por consulta no entero o fuera de rango: no se propaga', async () => {
        mockProbe(healthOk({ statement_timeout_ms: '60000; DROP' }), readinessOk());
        const body = await (await GET()).json();
        expect(body).not.toHaveProperty('statement_timeout_ms');
    });

    it('backend ok sin version: sin campo version', async () => {
        mockProbe(healthOk({ version: undefined }), readinessOk());
        const body = await (await GET()).json();
        expect(body.status).toBe('ok');
        expect(body).not.toHaveProperty('version');
    });

    it('un motor anterior sin frescura ni proveedores no se anuncia operativo', async () => {
        mockProbe(upstream(200, { status: 'ok', database: 'ok', schema: [] }), readinessOk());
        const res = await GET();
        expect(res.status).toBe(200);
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.components).toEqual({
            ...ALL_COMPONENTS_OK, news: 'unknown', notifications: 'unknown', providers: 'unknown',
        });
        expect(body.freshness).toEqual({
            scheduler: { lastRunAt: null }, news: { lastRunAt: null }, notifications: { lastRunAt: null },
        });
    });

    it('backend degradado por BD: degraded, reason database, componente database degradado', async () => {
        mockProbe(
            upstream(200, { status: 'degraded', database: 'error:OperationalError', version: 'main-22db97ba', schema: [] }),
            readinessOk({ ...ALL_CHECKS_OK, database: 'error:OperationalError' }),
        );
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('database');
        expect(body.components.database).toBe('degraded');
        expect(body.components.engine).toBe('degraded');
    });

    it('backend degradado por esquema: reason schema', async () => {
        mockProbe(
            upstream(200, { status: 'degraded', database: 'ok', version: 'main-22db97ba', schema: [{ error: 'MigrationError' }] }),
            readinessOk(),
        );
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('schema');
    });

    it('tareas programadas paradas conocidas: degradado, nunca operativo', async () => {
        mockProbe(
            healthOk({ scheduler: { enabled: true, running: false } }),
            readinessOk(),
        );
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('scheduler');
        expect(body.components.scheduler).toBe('down');
    });

    // Antes: scheduler externo «Sin comprobar» y agregado «Operativo» a la
    // vez, con ingestas de noticias/notificaciones de hacia dias. Sin
    // latidos que lo prueben, el agregado degrada y nombra el componente.
    const noHeartbeat = {
        scheduler: { enabled: false, running: null, external: true },
        freshness: { ...FRESHNESS, scheduler: { state: 'unknown', last_run_at: null } },
    };

    it('si readiness responde pero omite el check scheduler, ese check se degrada igual que queues', async () => {
        const { scheduler: _omitido, ...checksSinScheduler } = ALL_CHECKS_OK;
        mockProbe(healthOk(noHeartbeat), readinessOk(checksSinScheduler));
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('scheduler');
        expect(body.components.scheduler).toBe('degraded');
        expect(body.freshness.scheduler.lastRunAt).toBeNull();
    });

    it('sin readiness ni latido observable, scheduler sí queda en unknown y el agregado se degrada', async () => {
        mockProbe(healthOk(noHeartbeat), new Error('ECONNREFUSED'));
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('readiness');
        expect(body.components.scheduler).toBe('unknown');
    });

    it('latidos viejos de tareas: scheduler degradado y agregado degradado', async () => {
        mockProbe(
            healthOk({ scheduler: { enabled: false, running: null, external: true } }),
            readinessOk({ ...ALL_CHECKS_OK, scheduler: 'error:heartbeat_stale_news_refresh' }),
        );
        const body = await (await GET()).json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('scheduler');
        expect(body.components.scheduler).toBe('degraded');
    });

    // Cuota de IA agotada: readiness degrada sin 503 y /estado no puede
    // decir «Inteligencia artificial: Operativo» ni agregado ok.
    it('IA degradada por cuota: componente y agregado degradados, sin caída', async () => {
        mockProbe(healthOk(), readinessOk({ ...ALL_CHECKS_OK, llm: 'degraded:quota' }));
        const res = await GET();
        const body = await res.json();
        expect(res.status).toBe(200);
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('llm');
        expect(body.components.llm).toBe('degraded');
    });

    it('backend sin red: down, reason unreachable', async () => {
        mockProbe(new Error('ECONNREFUSED'), new Error('ECONNREFUSED'));
        const res = await GET();
        expect(res.status).toBe(503);
        expect((await res.json()).status).toBe('down');
    });

    it('lista blanca de version: una cadena ajena al formato no se propaga', async () => {
        mockProbe(
            upstream(200, { status: 'ok', database: 'ok', version: 'http://backend:8000/interno', schema: [] }),
            readinessOk(),
        );
        const body = await (await GET()).json();
        expect(body).not.toHaveProperty('version');
    });
});

// r33 + componentes: /estado espera la misma sonda en el servidor para
// pintar agregado y componentes en el HTML inicial.
describe('getServiceStatus/getBackendStatus: SSR de /estado', () => {
    it('todo ok -> ok con componentes', async () => {
        mockProbe(healthOk(), readinessOk());
        await expect(getServiceStatus()).resolves.toEqual({
            status: 'ok',
            impact: 'none',
            components: ALL_COMPONENTS_OK,
            freshness: EXPECTED_FRESHNESS,
            providerIssues: [],
            // Sin degradación no hay hora que pintar, ni en /estado ni
            // en la banda: el `since` compartido es null.
            since: null,
        });
    });

    it('la instantánea SSR comparte la lectura HTTP y no duplica el historial', async () => {
        mockProbe(healthOk(), readinessOk());
        const body = await (await GET()).json();
        const snapshot = await getBackendStatusSnapshot();
        expect(snapshot.status).toBe('ok');
        expect(snapshot.components).toEqual(body.components);
        expect(snapshot.freshness).toEqual(EXPECTED_FRESHNESS);
        expect(snapshot.history).toMatchObject({
            checks: 1, okChecks: 1, persistent: false,
            transitions: [{ status: 'ok', at: expect.any(String) }],
        });
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it('health ok con un componente caído -> degraded, nunca ok', async () => {
        mockProbe(healthOk(), readinessOk({ ...ALL_CHECKS_OK, qdrant: 'error:Timeout' }));
        const result = await getServiceStatus();
        expect(result.status).toBe('degraded');
        expect(result.components.search).toBe('degraded');
    });

    it('backend sin red -> down, sin rechazar', async () => {
        mockProbe(new Error('ECONNREFUSED'), new Error('ECONNREFUSED'));
        await expect(getBackendStatus()).resolves.toBe('down');
    });

    it('comparte la caché de 15 s con /api/backend-status: una sola sonda (2 fetch)', async () => {
        mockProbe(healthOk(), readinessOk());
        await expect(getBackendStatus()).resolves.toBe('ok');
        const res = await GET();
        expect(res.status).toBe(200);
        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
});
