import assert from 'node:assert/strict';
import test from 'node:test';
// @ts-expect-error -- node --test (--experimental-strip-types) exige la extension .ts
// en runtime; tsc la prohibe (TS5097). El supresor vive solo en este test.
import nextConfig from '../next.config.ts';

// A17 rendimiento: el optimizador de imagenes revalidaba cada variante
// casi al momento (minimumCacheTTL por defecto 60 s) y las capturas de
// public/landing salian con max-age=0, pagando el suelo TTFB en cada
// visita anonima. Ambos suelos de cache quedan fijados aqui.

type HeaderGroup = { source: string; headers: Array<{ key: string; value: string }> };

test('el optimizador cachea cada variante al menos un dia', () => {
    const ttl = (nextConfig.images as { minimumCacheTTL?: number } | undefined)?.minimumCacheTTL;
    assert.ok(typeof ttl === 'number' && ttl >= 86400, `minimumCacheTTL=${ttl}`);
});

test('las capturas de landing llevan Cache-Control publico de un dia', async () => {
    const groups = await (nextConfig.headers as () => Promise<HeaderGroup[]>)();
    const landing = groups.find((g) => g.source === '/landing/:path*');
    assert.ok(landing, 'falta el grupo de cabeceras de /landing');
    const cache = landing.headers.find((h) => h.key === 'Cache-Control')?.value ?? '';
    assert.match(cache, /public/);
    assert.match(cache, /max-age=86400/);
});
