import { describe, expect, it } from 'vitest';
import { DELETE, GET, POST } from '@/app/api/[...rest]/route';

describe('rutas de API inexistentes', () => {
    it('GET devuelve el 404 del contrato v1, no el not-found HTML ni el {error: "…"} viejo', async () => {
        const res = await GET();
        expect(res.status).toBe(404);
        expect(res.headers.get('Content-Type')).toContain('application/json');
        expect(res.headers.get('Cache-Control')).toBe('no-store');
        const body = await res.json();
        // Misma forma que la raíz /api/v1: code + message + request_id,
        // con la cabecera X-Request-Id llevando el mismo id.
        expect(body.error.code).toBe('not_found');
        expect(body.error.message).toMatch(/no encontrada/i);
        expect(body.error.message).toContain('/developers');
        expect(body.error.request_id).toMatch(/^[a-f0-9]{16}$/);
        expect(res.headers.get('x-request-id')).toBe(body.error.request_id);
        // Y el puntero a dónde vive el contrato real, para quien probó
        // una ruta previsible pero inexistente.
        expect(body.links).toEqual({
            developers: 'https://gerarai.es/developers',
            openapi: 'https://gerarai.es/api/v1/openapi.json?format=raw',
            mcp_discovery: 'https://gerarai.es/.well-known/mcp.json',
            mcp_endpoint: 'https://gerarai.es/api/mcp',
            api_catalog: 'https://gerarai.es/.well-known/api-catalog',
            llms_full: 'https://gerarai.es/llms-full.txt',
        });
    });

    it('el resto de métodos también devuelven 404 (no 405)', async () => {
        for (const handler of [POST, DELETE]) {
            const res = await handler();
            expect(res.status).toBe(404);
            const body = await res.json();
            expect(body.error.code).toBe('not_found');
        }
    });
});
