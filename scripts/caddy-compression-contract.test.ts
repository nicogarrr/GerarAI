import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('VM delegates response compression to Caddy instead of Node', () => {
    const config = readFileSync(new URL('../next.config.ts', import.meta.url), 'utf8');
    assert.match(config, /compress:\s*false/);
    assert.doesNotMatch(config, /compress:\s*true/);
    const caddy = readFileSync(new URL('../infra/caddy/Caddyfile', import.meta.url), 'utf8');
    assert.match(caddy, /encode\s+(?:zstd\s+gzip|gzip\s+zstd)/);
});

test('Caddy has CPU/memory headroom to terminate TLS and compress under concurrency', () => {
    const compose = readFileSync(new URL('../docker-compose.prod.yml', import.meta.url), 'utf8');
    const caddyBlock = compose.split(/\n  postgres:/)[0];
    const cpus = Number(caddyBlock.match(/cpus:\s*"([\d.]+)"/)?.[1]);
    const memoryMb = Number(caddyBlock.match(/memory:\s*(\d+)M/)?.[1]);
    // 0,10 CPU encolaba handshake TLS + zstd de todo el trafico (fluidez
    // 2026-12-12): el suelo protege que nadie lo vuelva a estrangular.
    assert.ok(cpus >= 0.5, `caddy cpus ${cpus} < 0.5`);
    assert.ok(memoryMb >= 256, `caddy memory ${memoryMb}M < 256M`);
});
