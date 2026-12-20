// Test de integración opcional: CADDY_BIN=caddy node --test scripts/caddy-public-share-404.test.mjs
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { connect as connectH2 } from 'node:http2';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout } from 'node:timers/promises';
import test from 'node:test';

const BASE = 'upstream-fixture';
const accept = { Accept: 'text/html' };
const upstreamHopHeaders = {
    Connection: 'keep-alive, X-Upstream-Hop',
    'Keep-Alive': 'timeout=5',
    'Proxy-Connection': 'keep-alive',
    'Proxy-Authenticate': 'Basic realm="fixture"',
    'Proxy-Authorization': 'fixture',
    TE: 'trailers',
    Upgrade: 'fixture',
    'Alt-Svc': 'h3=":65535"',
    'X-Upstream-Hop': 'not for the client',
};
const upstream = (req, res) => {
    const { pathname, searchParams } = new URL(req.url, 'http://127.0.0.1');
    const json = searchParams.get('fixture') === 'json';
    res.writeHead(pathname.endsWith('/ok') ? 200 : pathname.endsWith('/busy') ? 429 : 404, {
        'Content-Type': json ? 'application/json' : 'text/html; charset=utf-8',
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'",
        'X-GerarAI-Build': 'fixture',
        'X-Content-Type-Options': 'nosniff',
        ...upstreamHopHeaders,
        ...(req.method === 'GET' ? { Trailer: 'X-Upstream-Trailer' } : {}),
        'ETag': '"synthetic-upstream-entity"',
    });
    if (req.method === 'GET') {
        res.addTrailers({ 'X-Upstream-Trailer': 'not for the client' });
    }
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
    const tlsPort = await freePort();
    const directory = mkdtempSync(join(tmpdir(), 'gerarai-caddy-share-fixture-'));
    t.after(() => rmSync(directory, {recursive: true, force: true}));
    const front = `http://127.0.0.1:${port}`;
    const frontTls = `https://localhost:${tlsPort}`;
    const configFile = join(directory, 'Caddyfile');
    const config = readFileSync(new URL('../infra/caddy/Caddyfile', import.meta.url), 'utf8')
        .replace('{$BACKEND_DOMAIN}', 'http://127.0.0.1:' + await freePort())
        .replace('{$FRONTEND_DOMAIN:gerarai.es} {', `${front}, ${frontTls} {\n\ttls internal`)
        .replace('gerarai.duckdns.org {', 'http://127.0.0.1:' + await freePort() + ' {')
        .replaceAll(/gerarai-frontend:3000|backend:8000/g, `127.0.0.1:${fixture.address().port}`);
    writeFileSync(configFile, '{\n\tadmin off\n\tauto_https disable_redirects\n\tskip_install_trust\n}\n' + config);
    const caddy = spawn(process.env.CADDY_BIN, ['run', '--config', configFile, '--adapter', 'caddyfile'], {cwd: directory, env: { ...process.env, XDG_DATA_HOME: directory, XDG_CONFIG_HOME: directory }});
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
                assert.equal(response.headers.get('x-gerarai-build'), 'fixture');
                assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
                for (const key of [...Object.keys(upstreamHopHeaders), 'Trailer']) assert.equal(response.headers.get(key), null, key);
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
    await t.test('HTTP/2 sobre TLS: /l y /t devuelven 404 HTML sin cabeceras de salto', async t => {
        const ca = readFileSync(join(directory, 'caddy', 'pki', 'authorities', 'local', 'root.crt'));
        const session = connectH2(frontTls, { ca });
        t.after(() => session.destroy());
        await once(session, 'connect');
        assert.equal(session.alpnProtocol, 'h2');
        for (const prefix of ['/l', '/t']) {
            for (const lang of ['es', 'en']) {
                await t.test(`${prefix} ${lang}`, async () => {
                    const stream = session.request({ ':path': `${prefix}/synthetic_missing?lang=${lang}`, accept: 'text/html' });
                    const [headers] = await once(stream, 'response');
                    assert.equal(headers[':status'], 404);
                    assert.equal(headers['content-language'], lang);
                    assert.equal(headers['x-gerarai-build'], 'fixture');
                    assert.equal(headers['x-content-type-options'], 'nosniff');
                    assert.equal(headers['cache-control'], 'private, no-store');
                    // Alt-Svc puede ser anunciado por el Caddy de cara al cliente, no por el origen.
                    assert.doesNotMatch(headers['alt-svc'] ?? '', /65535/);
                    for (const key of [...Object.keys(upstreamHopHeaders).filter(k => k !== 'Alt-Svc'), 'Trailer', 'Transfer-Encoding']) {
                        assert.equal(headers[key.toLowerCase()], undefined, key);
                    }
                    let html = '';
                    stream.setEncoding('utf8');
                    for await (const chunk of stream) html += chunk;
                    assert.match(html, new RegExp(`<html lang="${lang}">`));
                    assert.match(html, /<main aria-labelledby="not-found-title">[\s\S]*<h1[\s\S]*<a href=/);
                    assert.doesNotMatch(html, /upstream-fixture|synthetic_missing|<script/i);
                });
            }
        }
    });
    for (const path of ['/empresa/missing', '/other/missing']) {
        const response = await get(path);
        assert.equal(response.status, 404);
        assert.equal(await response.text(), BASE);
    }
    assert.doesNotMatch(log, /synthetic_missing/);
});
