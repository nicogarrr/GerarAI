// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

// La ruta lee FMP_BACKEND_URL al cargar el módulo (como en el runtime de Next):
// hay que fijarlo ANTES de importarla.
vi.hoisted(() => {
    process.env.FMP_BACKEND_URL = 'http://backend:8000';
});

import { GET } from '@/app/api/health/data-sources/route';
import { resetPublicProbeCacheForTests } from '@/lib/system/public-probe-cache';

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    fetchMock.mockReset();
    resetPublicProbeCacheForTests();
});

const upstream = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

// A13 H5: /api/health/data-sources existe en el backend con carril anónimo
// (solo overall_status) pero no estaba expuesta en este dominio (404
// catch-all). El proxy la expone en agregado, sin reenviar credenciales:
// el detalle (vendors, cuotas, frenos) sigue exigiendo token en el backend.
describe('/api/health/data-sources: proxy público agregado', () => {
    it('backend sano: 200 con el overall_status tal cual', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { overall_status: 'healthy' }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ overall_status: 'healthy' });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(String(fetchMock.mock.calls[0][0])).toBe('http://backend:8000/api/health/data-sources');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
    });

    it('backend degradado: 200 con overall_status degraded', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { overall_status: 'degraded' }));
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ overall_status: 'degraded' });
    });

    it('backend sin red: 503 {overall_status: unknown}', async () => {
        fetchMock.mockRejectedValueOnce(new Error('ECONNREFUSED'));
        const res = await GET();
        expect(res.status).toBe(503);
        expect(await res.json()).toEqual({ overall_status: 'unknown' });
    });

    it('backend con HTTP 500: 502 {overall_status: unknown}', async () => {
        fetchMock.mockResolvedValueOnce(upstream(500, { detail: 'boom' }));
        const res = await GET();
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ overall_status: 'unknown' });
    });

    it('backend con cuerpo ajeno al contrato: 502 {overall_status: unknown}', async () => {
        fetchMock.mockResolvedValueOnce(upstream(200, { sources: [] }));
        const res = await GET();
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ overall_status: 'unknown' });
    });

    it('lista blanca: si el backend devolviera detalle, nunca sale en público', async () => {
        fetchMock.mockResolvedValueOnce(
            upstream(200, {
                overall_status: 'degraded',
                sources: [{ name: 'Vendor', quota: 3 }],
                provider_brakes: [{ ttl: 60 }],
            }),
        );
        const res = await GET();
        expect(res.status).toBe(200);
        expect(await res.json()).toEqual({ overall_status: 'degraded' });
    });
});
