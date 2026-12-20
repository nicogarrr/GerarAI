import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import test from 'node:test';
import { checkRelease, measureH2 } from './check-public-share-release.mjs';

const expected = 'a'.repeat(40);
const wrong = 'b'.repeat(8);
const build = 'a'.repeat(8);
const root = { headers: { ':status': 200, 'x-gerarai-build': build }, body: '' };
const health = { headers: { ':status': 200 }, body: JSON.stringify({ status: 'ok', database: 'ok', version: `main-${build}` }) };
function document(path) {
    const lang = new URLSearchParams(path.split('?')[1]).get('lang');
    const [title, href, exit] = lang === 'es' ? ['Página no encontrada', '/', 'Volver al inicio'] : ['Page not found', '/en', 'Back to home'];
    return { headers: { ':status': 404, 'content-language': lang, 'x-gerarai-build': build,
        'cache-control': 'private, no-store', 'referrer-policy': 'no-referrer', 'x-robots-tag': 'noindex, nofollow',
        'content-type': 'text/html; charset=utf-8' },
    body: `<html lang="${lang}"><body><h1 id="not-found-title">${title}</h1><nav><a href="${href}">${exit}</a></nav></body></html>` };
}
function fixture(overrides = {}) {
    const seen = [];
    return { seen, measure: async (origin, requests) => requests.map(({ path, accept }) => {
        seen.push({ origin, path, accept });
        return structuredClone(overrides[path] ?? (path === '/' ? root : path === '/api/health' ? health : document(path)));
    }) };
}

test('corte de app y firma del fallback se acreditan por separado con seis lecturas fijas', async () => {
    const { seen, measure } = fixture();
    const result = await checkRelease(expected, measure);
    assert.equal(result.ok, true);
    assert.equal(result.app.ok, true);
    assert.equal(result.pub06.ok, true);
    assert.deepEqual(seen.map(item => item.origin + item.path).sort(), [
        'https://51.170.37.134.sslip.io/api/health', 'https://gerarai.es/',
        'https://gerarai.es/l/invalid?lang=en', 'https://gerarai.es/l/invalid?lang=es',
        'https://gerarai.es/t/invalid?lang=en', 'https://gerarai.es/t/invalid?lang=es',
    ]);
    assert.equal(seen.find(item => item.path === '/api/health').accept, 'application/json');
    assert.ok(seen.filter(item => item.path !== '/api/health').every(item => item.accept === 'text/html'));
});

test('un reset H2 con app sana es fallo PUB-06, sin sustituirlo por H1', async () => {
    const { measure } = fixture({ '/l/invalid?lang=es': { error: 'ERR_HTTP2_STREAM_ERROR' } });
    const result = await checkRelease(expected, measure);
    assert.equal(result.ok, false);
    assert.equal(result.app.ok, true);
    assert.equal(result.pub06.ok, false);
    assert.equal(result.pub06.documents[0].error, 'ERR_HTTP2_STREAM_ERROR');
});

test('rechaza build ajeno, salud degradada, las páginas de Next y la firma incorrecta', async () => {
    const noFallback = document('/t/invalid?lang=es');
    noFallback.headers['content-language'] = 'en';
    noFallback.headers['x-gerarai-build'] = wrong;
    noFallback.headers['keep-alive'] = 'timeout=5';
    noFallback.headers['cache-control'] = 'public';
    noFallback.body = `<!--${noFallback.body}--><script>/* serialized page */</script>`;
    const { measure } = fixture({
        '/': { headers: { ':status': 200, 'x-gerarai-build': wrong }, body: '' },
        '/api/health': { ...health, body: JSON.stringify({ status: 'degraded', database: 'ok', version: `main-${build}` }) },
        '/t/invalid?lang=es': noFallback,
    });
    const result = await checkRelease(expected, measure);
    assert.equal(result.ok, false);
    assert.equal(result.app.frontend.ok, false);
    assert.equal(result.app.backend.healthy, false);
    assert.deepEqual(result.pub06.documents[2].failures, [
        'wrong_locale', 'missing_fallback_signature', 'different_build', 'hop_by_hop_header', 'no_static_heading_or_exit',
    ]);
});

test('una configuración sana no sustituye a la salud de la app y solo acepta SHA completo', async () => {
    let calls = 0;
    await assert.rejects(checkRelease(build, () => calls++), /EXPECTED_FULL_SHA_REQUIRED/);
    assert.equal(calls, 0);
    const { measure } = fixture({ '/api/health': { headers: { ':status': 500 }, body: '<html>' } });
    const result = await checkRelease(expected, measure);
    assert.equal(result.pub06.ok, true);
    assert.equal(result.app.backend.error, 'INVALID_HEALTH_JSON');
    assert.equal(result.ok, false);
});

function fakeTransport(scenario, alpnProtocol = 'h2') {
    const requests = [];
    const session = Object.assign(new EventEmitter(), { alpnProtocol, destroyed: false,
        destroy() { this.destroyed = true; },
        request(headers) {
            requests.push(headers);
            const stream = Object.assign(new EventEmitter(), {
                destroy() { this.emit('close'); },
                end() {
                    queueMicrotask(() => scenario(stream, headers));
                },
            });
            return stream;
        },
    });
    return { session, requests };
}

test('transport fuerza GET document, registra errores por stream y destruye la sesión', async () => {
    const { session, requests } = fakeTransport((stream, headers) => {
        if (headers[':path'] === '/fail') {
            stream.emit('error', Object.assign(new Error('bad stream'), { code: 'ERR_HTTP2_STREAM_ERROR' }));
            return;
        }
        stream.emit('response', { ':status': 404 });
        stream.emit('data', Buffer.from('body'));
        stream.emit('end');
    });
    const result = await measureH2('https://fixture.invalid', ['/ok', '/fail'].map(path => ({ path, accept: 'text/html', cap: 10 })), () => session);
    assert.deepEqual(result, [{ headers: { ':status': 404 }, body: 'body' }, { error: 'ERR_HTTP2_STREAM_ERROR' }]);
    assert.ok(requests.every(h => h[':method'] === 'GET' && h['sec-fetch-dest'] === 'document' && h['accept-encoding'] === 'identity'));
    assert.equal(session.destroyed, true);
});

test('transport rechaza un cuerpo que supera el límite y no da por negociado H2', async () => {
    const respond = stream => {
        stream.emit('response', { ':status': 404 });
        stream.emit('data', Buffer.from('body'));
        stream.emit('end');
    };
    const opts = [{ path: '/fixed', accept: 'text/html', cap: 2 }];
    const tooLarge = await measureH2('https://fixture.invalid', opts, () => fakeTransport(respond).session);
    const wrongProtocol = await measureH2('https://fixture.invalid', [{ ...opts[0], cap: 10 }], () => fakeTransport(respond, false).session);
    assert.deepEqual(tooLarge, [{ error: 'BODY_TOO_LARGE' }]);
    assert.deepEqual(wrongProtocol, [{ error: 'NO_H2_RESPONSE' }]);
});
