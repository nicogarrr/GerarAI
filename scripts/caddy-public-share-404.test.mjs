// Test de integración opcional: CADDY_BIN=caddy node --test scripts/caddy-public-share-404.test.mjs
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';
import test from 'node:test';

const BASE = 'upstream-fixture';
const accept = { Accept: 'text/html' };
const upstream = (req, res) => {
    const { pathname, searchParams } = new URL(req.url, 'http://127.0.0.1');
    const json = searchParams.get('fixture') === 'json';
    res.writeHead(pathname.endsWith('/ok') ? 200 : pathname.endsWith('/busy') ? 429 : 404, {
        'Content-Type': json ? 'application/json' : 'text/html; charset=utf-8',
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'",
        'X-Synthetic-Build': 'fixture',
        'ETag': '"synthetic-upstream-entity"',
    });
    res.end(BASE);
};
async function openServer(handler) {
    const server = createServer(handler).listen(0, '127.0.0.1');
    await once(server, 'listening');
    return server;
}
async function freePort() {
    const server = await openServer();
    const { port } = server.address();
    await new Promise(resolve => server.close(resolve));
    return port;
}

test('Caddy mantiene el 404 y solo da HTML autónomo a documentos de /l y /t', { skip: !process.env.CADDY_BIN, timeout: 15_000 }, async t => {
    const fixture = await openServer(upstream);
    t.after(() => fixture.close());
    const port = await freePort();
    const directory = mkdtempSync(join(tmpdir(), 'gerarai-caddy-share-fixture-'));
    t.after(() => rmSync(directory, {recursive: true, force: true}));
    const front = `http://127.0.0.1:${port}`;
    const configFile = join(directory, 'Caddyfile');
    const config = readFileSync(new URL('../infra/caddy/Caddyfile', import.meta.url), 'utf8')
        .replace('{$BACKEND_DOMAIN}', 'http://127.0.0.1:' + await freePort())
        .replace('{$FRONTEND_DOMAIN:gerarai.es}', front)
        .replace('gerarai.duckdns.org {', 'http://127.0.0.1:' + await freePort() + ' {')
        .replaceAll(/gerarai-frontend:3000|backend:8000/g, `127.0.0.1:${fixture.address().port}`);
    writeFileSync(configFile, '{\n\tadmin off\n\tauto_https off\n}\n' + config);
    const caddy = spawn(process.env.CADDY_BIN, ['run', '--config', configFile, '--adapter', 'caddyfile'], {cwd:directory});
    let log = '';
    caddy.stdout.on('data', chunk => { log += chunk; });
    caddy.stderr.on('data', chunk => { log += chunk; });
    let spawnError;
    caddy.on('error', err => { spawnError = err; });
    t.after(() => { if (caddy.exitCode === null) caddy.kill(); });
    const get = (path, headers = accept, method = 'GET') => fetch(front + path, {headers, method, redirect:'error', signal: AbortSignal.timeout(1500)});
    let ready = false;
    for (let i = 0; i < 35 && !spawnError && caddy.exitCode === null; i++) {
        try { await get('/ready/ok'); ready = true; break; } catch { await setTimeout(100); }
    }
    assert.ok(ready, spawnError?.message ?? log);
    for (const prefix of ['/l', '/t']) {
        await t.test(`${prefix}: 404 autónomo, idioma explícito/cookie/default y HEAD`, async () => {
            for (const [query, cookie, lang] of [['','', 'es'],['','gerarai_locale=en-US','en'],['?lang=es','gerarai_locale=en','es'],['?lang=en','gerarai_locale=es','en']]) {
                const response = await get(prefix + '/synthetic_missing' + query, {...accept, Cookie:cookie});
                assert.equal(response.status, 404);
                assert.equal(response.headers.get('content-language'), lang);
                assert.equal(response.headers.get('cache-control'), 'private, no-store');
                assert.equal(response.headers.get('referrer-policy'), 'no-referrer');
                assert.equal(response.headers.get('x-robots-tag'), 'noindex, nofollow');
                assert.match(response.headers.get('content-security-policy'), /default-src 'none'/);
                assert.equal(response.headers.get('x-synthetic-build'), 'fixture');
                assert.equal(response.headers.get('etag'), null);
                const html = await response.text();
                assert.match(html, new RegExp(`<html lang="${lang}">`));
                assert.match(html, /<main aria-labelledby="not-found-title">[\s\S]*<h1[\s\S]*<a href=/);
                assert.doesNotMatch(html, /upstream-fixture|synthetic_missing|<script/i);
            }
            const head = await get(prefix + '/synthetic_missing?lang=en', accept, 'HEAD');
            assert.equal(head.status, 404);
            assert.equal(head.headers.get('content-language'), 'en');
            assert.equal(await head.text(), '');
        });
        await t.test(`${prefix}: no altera éxitos, 429, JSON, acciones, RSC ni prefetch`, async () => {
            for (const [tail, status, headers, method] of [
                ['/ok',200,accept], ['/busy',429,accept], ['/missing?fixture=json',404,accept],
                ['/missing',404,{Accept:'application/json'}], ['/missing',404,accept,'POST'],
                ['/nested/missing',404,accept], ['/missing?_rsc=fixture',404,accept],
                ...['RSC','Next-Router-State-Tree','Next-Router-Prefetch','Next-Router-Segment-Prefetch','Next-Url'].map(h=>['/missing',404,{...accept,[h]:'1'}]),
                ['/missing',404,{...accept,Purpose:'prefetch'}], ['/missing',404,{...accept,'Sec-Purpose':'prefetch'}],
                ['/missing',404,{...accept,'Sec-Fetch-Dest':'iframe'}],
            ]) {
                const response = await get(prefix + tail, headers, method);
                assert.equal(response.status, status);
                assert.equal(await response.text(), BASE, JSON.stringify([tail, headers, method]));
                assert.equal(response.headers.get('etag'), '"synthetic-upstream-entity"');
            }
        });
    }
    for (const path of ['/empresa/missing', '/other/missing']) {
        const response = await get(path);
        assert.equal(response.status, 404);
        assert.equal(await response.text(), BASE);
    }
    assert.doesNotMatch(log, /synthetic_missing/);
});
