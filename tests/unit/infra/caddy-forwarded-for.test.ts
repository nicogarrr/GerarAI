import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

// La puerta de altas se fia del ultimo x-forwarded-for. Eso solo es cierto mientras
// Caddy no confie en cabeceras del cliente (ver docs/SIGNUP_AUTO_APPROVE.md).
const caddyfile = readFileSync(join(process.cwd(), 'infra/caddy/Caddyfile'), 'utf8')
    .split('\n')
    .filter((line) => !line.trim().startsWith('#'))
    .join('\n');

describe('Caddyfile y la IP de la puerta de altas', () => {
    it('no define trusted_proxies (Caddy ignora el x-forwarded-for del cliente)', () => {
        expect(caddyfile).not.toMatch(/trusted_proxies/i);
    });
    it('no reescribe x-forwarded-for ni x-real-ip con header_up', () => {
        expect(caddyfile).not.toMatch(/header_up[^\n]*x-forwarded-for/i);
        expect(caddyfile).not.toMatch(/header_up[^\n]*x-real-ip/i);
    });
    it('sigue habiendo reverse_proxy (el test no pasa por un fichero vacio)', () => {
        expect(caddyfile).toMatch(/reverse_proxy/);
    });
});
