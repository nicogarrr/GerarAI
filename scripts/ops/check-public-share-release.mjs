#!/usr/bin/env node
// Verificación post-release explícita. No instalar en el monitor periódico.
import { connect } from 'node:http2';
import { pathToFileURL } from 'node:url';

const FRONT = 'https://gerarai.es';
const BACK = 'https://51.170.37.134.sslip.io';
const TIMEOUT_MS = 5000;
const SHA = /^[\da-f]{40}$/;
const CASES = ['/l', '/t'].flatMap(prefix => ['es', 'en'].map(lang => ({
    path: `${prefix}/invalid?lang=${lang}`, lang,
})));
const COPY_FORBIDDEN = ['connection', 'keep-alive', 'proxy-connection', 'transfer-encoding', 'upgrade', 'trailer'];
const BUILD_MATCH = (value, expected) => value === expected || value === expected.slice(0, 8);

function streamResult(session, path, { accept, cap }) {
    return new Promise(resolve => {
        let stream;
        let timer;
        let finished = false;
        const finish = result => {
            if (finished) return;
            finished = true;
            clearTimeout(timer);
            resolve(result);
        };
        try {
            stream = session.request({
                ':method': 'GET', ':path': path, accept, 'accept-encoding': 'identity',
                ...(accept === 'text/html' ? { 'sec-fetch-dest': 'document' } : {}),
            });
        } catch (error) {
            finish({ error: error.code ?? 'H2_REQUEST_FAILED' });
            return;
        }
        let headers;
        let length = 0;
        const chunks = [];
        timer = setTimeout(() => { finish({ error: 'H2_TIMEOUT' }); stream.destroy(); }, TIMEOUT_MS);
        stream.on('response', value => { headers = value; });
        stream.on('data', chunk => {
            length += chunk.length;
            if (length > cap) { finish({ error: 'BODY_TOO_LARGE' }); stream.destroy(); }
            else chunks.push(chunk);
        });
        stream.on('end', () => finish(headers && session.alpnProtocol === 'h2'
            ? { headers, body: Buffer.concat(chunks).toString('utf8') }
            : { error: 'NO_H2_RESPONSE' }));
        stream.on('error', error => finish({ error: error.code ?? 'H2_STREAM_FAILED' }));
        stream.on('close', () => finish({ error: 'H2_STREAM_CLOSED' }));
        stream.end();
    });
}

export async function measureH2(origin, requests, open = connect) {
    let session;
    try {
        session = open(origin);
    } catch (error) {
        return requests.map(() => ({ error: error.code ?? 'H2_CONNECT_FAILED' }));
    }
    session.on('error', () => {}); // Cada stream informa su propio fallo; no escapar un error tardío de la sesión.
    try {
        return await Promise.all(requests.map(({ path, ...options }) => streamResult(session, path, options)));
    } finally {
        session.destroy();
    }
}

function appFront(result, expected) {
    if (result.error) return { error: result.error };
    const { headers } = result;
    const build = headers['x-gerarai-build'];
    return { status: headers[':status'], build: build ?? null,
        ok: headers[':status'] === 200 && BUILD_MATCH(build, expected) };
}

function appBack(result, expected) {
    if (result.error) return { error: result.error };
    const { headers, body } = result;
    let data;
    try { data = JSON.parse(body); } catch { return { error: 'INVALID_HEALTH_JSON', status: headers[':status'] }; }
    const version = typeof data?.version === 'string' && /^main-[\da-f]{8}(?:[\da-f]{32})?$/.test(data.version)
        ? data.version : null;
    const healthy = data?.status === 'ok' && data?.database === 'ok';
    return { status: headers[':status'], version, healthy,
        ok: headers[':status'] === 200 && healthy && BUILD_MATCH(version?.slice(5), expected) };
}

function fallback(result, { path, lang }, expected) {
    if (result.error) return { path, lang, error: result.error, ok: false };
    const { headers, body } = result;
    const title = lang === 'es' ? 'Página no encontrada' : 'Page not found';
    const home = lang === 'es' ? 'href="/">Volver al inicio</a>' : 'href="/en">Back to home</a>';
    const failures = [];
    if (headers[':status'] !== 404) failures.push('status_not_404');
    if (headers['content-language'] !== lang || !body.includes(`<html lang="${lang}">`)) failures.push('wrong_locale');
    if (headers['cache-control'] !== 'private, no-store' || headers['x-robots-tag'] !== 'noindex, nofollow'
        || headers['referrer-policy'] !== 'no-referrer' || headers['content-type'] !== 'text/html; charset=utf-8'
        || headers.location !== undefined) failures.push('missing_fallback_signature');
    if (!BUILD_MATCH(headers['x-gerarai-build'], expected)) failures.push('different_build');
    if (COPY_FORBIDDEN.some(header => Object.hasOwn(headers, header))) failures.push('hop_by_hop_header');
    // Fixed authored fallback, not a general-purpose HTML parser. Neither a
    // serialized Next payload nor a commented-out marker can pass as a document.
    const document = body.replace(/<!--[\s\S]*?-->/g, '');
    const nav = document.match(/<nav\b[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? '';
    if (!document.includes(`<h1 id="not-found-title">${title}</h1>`) || !nav.includes(home)
        || /<script\b/i.test(document)) failures.push('no_static_heading_or_exit');
    return { path, lang, status: headers[':status'], ok: failures.length === 0, failures };
}

export async function checkRelease(expected, measure = measureH2) {
    if (!SHA.test(expected)) throw new Error('EXPECTED_FULL_SHA_REQUIRED');
    const html = (path, cap = 16_384) => ({ path, cap, accept: 'text/html' });
    const [[front, ...pages], [back]] = await Promise.all([
        measure(FRONT, [html('/', 512_000), ...CASES.map(({ path }) => html(path))]),
        measure(BACK, [{ path: '/api/health', cap: 65_536, accept: 'application/json' }]),
    ]);
    const frontend = appFront(front, expected);
    const backend = appBack(back, expected);
    const documents = CASES.map((item, i) => fallback(pages[i], item, expected));
    const app = { ok: Boolean(frontend.ok && backend.ok), frontend, backend };
    const pub06 = { ok: documents.every(result => result.ok), protocol: 'h2', documents };
    return { ok: app.ok && pub06.ok, expectedSha: expected, app, pub06 };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    if (process.argv.length !== 3 || !SHA.test(process.argv[2])) {
        console.error('Uso: node scripts/ops/check-public-share-release.mjs <SHA completo esperado>');
        process.exitCode = 2;
    } else {
        try {
            const result = await checkRelease(process.argv[2]);
            console.log(JSON.stringify(result, null, 2));
            process.exitCode = result.ok ? 0 : 1;
        } catch (error) {
            console.error(`No se pudo generar el recibo: ${error.code ?? 'CHECK_FAILED'}`);
            process.exitCode = 1;
        }
    }
}
