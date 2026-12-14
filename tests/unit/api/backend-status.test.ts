// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

// La ruta lee FMP_BACKEND_URL al cargar el módulo (como en el runtime de Next):
// hay que fijarlo ANTES de importarla.
vi.hoisted(() => {
    process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

import { GET } from '@/app/api/backend-status/route';
import { getBackendStatus } from '@/lib/system/backend-status-probe';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    fetchMock.mockReset();
    resetPublicProbeCacheForTests();
});

const upstream = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

// A13 H2: /api/backend-status solo decía ok/down, sin versión ni motivo: desde
// fuera no se podía confirmar qué despliegue estaba vivo ni distinguir caído
// de degradado. Ahora propaga la version del /api/health del backend y el
// motivo cuando el estado no es ok.
describe('/api/backend-status: version y motivo', () => {
    it('backend ok: {status: ok, version} y llama a /api/health del backend', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', version: 'main-22db97ba', schema: [] }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ status: 'ok', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' }, version: 'main-22db97ba' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(String(fetchMock.mock.calls[0][0])).toBe('http://backend:8000/api/health');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('propaga el techo por consulta efectivo si es un entero plausible (A15)', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', version: 'main-22db97ba', schema: [], statement_timeout_ms: 60000 }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'ok', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' }, version: 'main-22db97ba', statement_timeout_ms: 60000 });
    });

    it('techo por consulta no entero o fuera de rango: no se propaga', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', version: 'main-22db97ba', schema: [], statement_timeout_ms: '60000; DROP' }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'ok', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' }, version: 'main-22db97ba' });
    });

    it('backend ok sin version: {status: ok} sin campo version', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ok', database: 'ok', schema: [] }));
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'ok', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' } });
    });

    it('backend degradado por BD: {status: degraded, version, reason: database}', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', database: 'error:OperationalError', version: 'main-22db97ba', schema: [] }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'degraded', components: { web: 'ok', engine: 'ok', database: 'down', schema: 'ok', scheduler: 'unknown' }, version: 'main-22db97ba', reason: 'database' });
    });

    it('backend degradado por esquema: reason schema', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', database: 'ok', version: 'main-22db97ba', schema: [{ error: 'MigrationError' }] }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'degraded', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'degraded', scheduler: 'unknown' }, version: 'main-22db97ba', reason: 'schema' });
    });

    it('backend degradado sin detalle: reason degraded', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'degraded', database: 'ok', version: 'main-22db97ba', schema: [] }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'degraded', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' }, version: 'main-22db97ba', reason: 'degraded' });
    });

    it('backend sin red: {status: down, reason: unreachable}', async () => {
        fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({ status: 'down', components: { web: 'ok', engine: 'down', database: 'unknown', schema: 'unknown', scheduler: 'unknown' }, reason: 'unreachable' });
    });

    it('backend con HTTP 500: 503 {status: down, reason: unreachable}', async () => {
        fetchMock.mockResolvedValueOnce(upstream(500, { detail: 'boom' }));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({ status: 'down', components: { web: 'ok', engine: 'down', database: 'unknown', schema: 'unknown', scheduler: 'unknown' }, reason: 'unreachable' });
    });

    it('tareas programadas paradas conocidas: degradado, nunca operativo', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', schema: [], scheduler: { enabled: true, running: false } }),
        );
        const res = await GET();
        const body = await res.json();
        expect(body.status).toBe('degraded');
        expect(body.reason).toBe('scheduler');
        expect(body.components.scheduler).toBe('down');
    });

    it('scheduler externo no observable (running null): unknown, no operativo inventado', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', schema: [], scheduler: { enabled: false, running: null, external: true } }),
        );
        const res = await GET();
        const body = await res.json();
        expect(body.status).toBe('ok');
        expect(body.components.scheduler).toBe('unknown');
    });

    it('lista blanca de version: una cadena ajena al formato no se propaga', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, { status: 'ok', database: 'ok', version: 'http://backend:8000/interno', schema: [] }),
        );
        const res = await GET();
        expect(await res.json()).toEqual({ status: 'ok', components: { web: 'ok', engine: 'ok', database: 'ok', schema: 'ok', scheduler: 'unknown' } });
    });
});

// r33: /estado espera la misma sonda en el servidor para pintar el estado
// real en el HTML inicial (antes solo «Comprobando…» hasta montar el
// cliente). getBackendStatus nunca rechaza: caído es 'down', no excepción.
describe('getBackendStatus: estado en lenguaje llano para SSR de /estado', () => {
    it('backend ok -> ok', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'ok', database: 'ok', schema: [] }));
        await expect(getBackendStatus()).resolves.toBe('ok');
    });

    it('backend degradado -> degraded', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { status: 'degraded', database: 'error:X', schema: [] }));
        await expect(getBackendStatus()).resolves.toBe('degraded');
    });

    it('backend sin red -> down, sin rechazar', async () => {
        fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        await expect(getBackendStatus()).resolves.toBe('down');
    });

    it('comparte la caché de 5 s con /api/backend-status: una sola sonda', async () => {
        fetchMock.mockResolvedValue(upstream(200, { status: 'ok', database: 'ok', schema: [] }));
        await expect(getBackendStatus()).resolves.toBe('ok');
        const res = await GET();
        expect(res.status).toBe(200);
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
});
