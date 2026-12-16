import { createHash } from 'node:crypto';

import { describe, expect, it } from 'vitest';

import { GET } from '@/app/.well-known/mcp.json/route';

// SHA-256 de los 1208 bytes del JSON en español antes de mover la prosa.
// Fija también el texto, las cabeceras anunciadas y los campos de protocolo.
const DISCOVERY_ES_SHA256 = '729863cc08f7946d873548d62b1fe5090b4064719b1a726b8e2ed5dd83c09ffc';
const DISCOVERY_URL = 'https://gerarai.es/.well-known/mcp.json';
const handle: (request: Request) => Response = GET;

const englishRequests: Array<Record<string, string>> = [
    { 'Accept-Language': 'en-US,en;q=0.9' },
    { Cookie: 'gerarai_locale=en' },
    { 'Accept-Language': 'en-US,en;q=0.9', Cookie: 'gerarai_locale=en' },
];

describe('discovery MCP público', () => {
    it('conserva byte a byte el JSON en español y su caché pública', async () => {
        const response = handle(new Request(DISCOVERY_URL));
        expect(response.status).toBe(200);
        expect(response.headers.get('content-type')).toMatch(/^application\/json\b/);
        expect(response.headers.get('cache-control')).toBe('public, max-age=86400');
        expect(response.headers.get('vary')).toBeNull();
        const body = Buffer.from(await response.arrayBuffer());
        expect(body).toHaveLength(1208);
        expect(createHash('sha256').update(body).digest('hex')).toBe(DISCOVERY_ES_SHA256);
    });

    it.each(englishRequests)('sirve el mismo discovery con %j', async (headers) => {
        const plain = handle(new Request(DISCOVERY_URL));
        const other = handle(new Request(DISCOVERY_URL, { headers }));
        expect(other.status).toBe(plain.status);
        expect(other.headers.get('cache-control')).toBe(plain.headers.get('cache-control'));
        expect(other.headers.get('vary')).toBeNull();
        expect(Buffer.from(await other.arrayBuffer())).toEqual(Buffer.from(await plain.arrayBuffer()));
    });
});
