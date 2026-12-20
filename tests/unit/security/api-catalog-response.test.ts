import { describe, expect, it } from 'vitest';

import { GET } from '@/app/.well-known/api-catalog/route';

describe('catálogo de APIs público (RFC 9727)', () => {
    it('sirve el linkset con su tipo y caché pública', async () => {
        const response = GET();
        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toBe(
            'application/linkset+json',
        );
        expect(response.headers.get('cache-control')).toBe(
            'public, max-age=86400',
        );
        const body = await response.json();
        expect(Array.isArray(body.linkset)).toBe(true);
        const anchors = body.linkset.map(
            (entry: { anchor: string }) => entry.anchor,
        );
        expect(anchors).toEqual([
            'https://gerarai.es/api/v1',
            'https://gerarai.es/api/mcp',
        ]);
        // La descripción de la v1 es el OpenAPI importable, no el
        // envoltorio {data, meta}: un cliente generado desde el
        // catálogo tiene que poder importarlo tal cual.
        expect(body.linkset[0]['service-desc']).toEqual([
            {
                href: 'https://gerarai.es/api/v1/openapi.json?format=raw',
                type: 'application/vnd.oai.openapi+json;version=3.1',
            },
        ]);
        expect(body.linkset[1]['service-desc'][0].href).toBe(
            'https://gerarai.es/.well-known/mcp.json',
        );
    });
});
