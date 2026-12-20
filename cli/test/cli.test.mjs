import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { CliError, createClient, httpError, sessionCookieFromHeaders, unwrapSection } from '../src/client.mjs';
import { configPath, loadConfig, maskSecret, normalizeBaseUrl, saveConfig } from '../src/config.mjs';
import { cellText, findRows, renderKeyValues, renderTable } from '../src/format.mjs';
import { parseArgs, run } from '../src/main.mjs';

function tempEnv() {
    const dir = mkdtempSync(join(tmpdir(), 'gerarai-cli-'));
    return { GERARAI_CONFIG: join(dir, 'config.json') };
}

test('config: ruta XDG, guardado 0600, env manda sobre fichero', () => {
    assert.equal(configPath({ XDG_CONFIG_HOME: '/x' }), '/x/gerarai/config.json');
    const env = tempEnv();
    saveConfig({ apiKey: 'secreta1234', apiKeyOrigin: 'https://gerarai.es', email: 'a@b.es' }, env);
    assert.equal(statSync(env.GERARAI_CONFIG).mode & 0o777, 0o600);
    const config = loadConfig(env);
    assert.equal(config.apiKey, 'secreta1234');
    assert.equal(config.baseUrl, 'https://gerarai.es');
    assert.equal(loadConfig({ ...env, GERARAI_BASE_URL: 'http://localhost:3000/' }).baseUrl, 'http://localhost:3000');
    saveConfig({ apiKey: null }, env);
    assert.equal(JSON.parse(readFileSync(env.GERARAI_CONFIG, 'utf8')).apiKey, undefined);
});

test('maskSecret nunca enseña el secreto entero', () => {
    assert.equal(maskSecret(null), '(sin definir)');
    assert.equal(maskSecret('corta'), '••••');
    assert.equal(maskSecret('abcdefghijklmnop'), 'abcd…mnop');
});

test('format: tabla, clave-valor y filas', () => {
    const table = renderTable([{ ticker: 'NVDA', precio: 123.456 }, { ticker: 'MSFT', precio: null }]);
    assert.match(table, /ticker\s+precio/);
    assert.match(table, /NVDA\s+123\.46/);
    assert.match(table, /MSFT\s+—/);
    assert.equal(renderTable([]), '(sin resultados)');
    assert.match(renderKeyValues({ a: 1, b: { c: 'x' } }), /b:\n {2}c: x/);
    assert.deepEqual(findRows({ items: [1] }), [1]);
    assert.equal(cellText([1, 'a']), '1, a');
});

test('unwrapSection y errores HTTP con pista', () => {
    assert.deepEqual(unwrapSection({ data: [1], error: null }), [1]);
    assert.throws(() => unwrapSection({ data: null, error: 'boom' }, '/x'), CliError);
    assert.match(httpError(401, '{"error":"No autenticado"}', '/x').hint, /gerarai login/);
    assert.match(httpError(401, '{"error":{"code":"unauthorized"}}', '/api/v1/me').hint, /gerarai key show/);
    assert.match(
        httpError(403, '{"error":{"code":"forbidden_scope","message":"Falta el scope screener:read"}}', '/api/v1/screener/screens').message,
        /Falta el scope screener:read/,
    );
    assert.deepEqual(unwrapSection({ data: { ok: 1 }, meta: { request_id: 'r1' } }), { ok: 1 });
    assert.match(httpError(429, '', '/x').message, /429/);
    assert.match(httpError(500, 'fallo', '/x').hint, /doctor/);
});

test('client: separa las credenciales por ruta, JSON y 401', async () => {
    const seen = [];
    const fetchImpl = async (url, init) => {
        seen.push({ url, init });
        if (url.endsWith('/api/home/portfolio')) {
            return new Response(JSON.stringify({ error: 'No autenticado' }), { status: 401 });
        }
        return new Response(JSON.stringify({ data: { ok: true }, error: null }), { status: 200 });
    };
    const client = createClient(
        { baseUrl: 'https://gerarai.es', sessionCookie: 's=1', apiKey: 'k123' },
        { fetchImpl },
    );
    assert.deepEqual(await client.getJson('/api/v1/me'), { ok: true });
    assert.equal(seen[0].init.headers.Cookie, undefined);
    assert.equal(seen[0].init.headers.Authorization, 'Bearer k123');
    assert.equal(seen[0].init.headers['X-API-Key'], undefined);
    await assert.rejects(() => client.getJson('/api/home/portfolio'), /No autenticado/);
    assert.equal(seen[1].init.headers.Cookie, 's=1');
    assert.equal(seen[1].init.headers.Authorization, undefined);
});

test('client: una redirección da un error sin procesar Location ni el cuerpo', async () => {
    const seen = [];
    const fetchImpl = async (url, init) => {
        seen.push({ url, redirect: init.redirect });
        const response = new Response('cuerpo de prueba omitido', {
            status: 302, headers: { Location: 'https://fixture.invalid/final' },
        });
        response.text = () => { throw new Error('no debe leer el cuerpo'); };
        return response;
    };
    const client = createClient({ baseUrl: 'https://gerarai.es', apiKey: 'sintetica' }, { fetchImpl });
    await assert.rejects(() => client.getJson('/api/v1/me'), (error) => {
        assert.equal(error.status, 302);
        assert.match(error.message, /no seguida/);
        assert.doesNotMatch(`${error.message} ${error.hint}`, /sintetica|fixture|omitido/);
        return true;
    });
    assert.deepEqual(seen, [{ url: 'https://gerarai.es/api/v1/me', redirect: 'manual' }]);
});

test('sessionCookieFromHeaders junta pares nombre=valor', () => {
    const headers = new Headers();
    headers.append('set-cookie', 'a=1; Path=/; HttpOnly');
    headers.append('set-cookie', 'b=2; Path=/');
    assert.equal(sessionCookieFromHeaders(headers), 'a=1; b=2');
});

test('parseArgs: flags con = y con valor, booleanas', () => {
    const { args, flags } = parseArgs(['valuation', 'NVDA', '--json', '--limit=5', '--sector', 'Tech']);
    assert.deepEqual(args, ['valuation', 'NVDA']);
    assert.deepEqual(flags, { json: true, limit: '5', sector: 'Tech' });
    // Una booleana no consume el siguiente argumento (antes «--json doctor»
    // imprimía la ayuda y «valuation --json NVDA» perdía el ticker).
    assert.deepEqual(parseArgs(['--json', 'doctor']), { args: ['doctor'], flags: { json: true } });
    assert.deepEqual(
        parseArgs(['valuation', '--json', 'NVDA']),
        { args: ['valuation', 'NVDA'], flags: { json: true } },
    );
    // El valor puede llevar «=» sin truncarse.
    assert.equal(parseArgs(['search', '--sector=A=B']).flags.sector, 'A=B');
});

test('run: opción desconocida o sin valor es error de uso (2), no se ignora', async () => {
    const env = tempEnv();
    const out = () => {};
    const err = () => {};
    assert.equal(await run(['doctor', '--jsoon'], { env, out, err }), 2);
    assert.equal(await run(['search', 'NVDA', '--limit'], { env, out, err }), 2);
    assert.equal(await run(['valuation', ...Array.from({ length: 21 }, (_, i) => `T${i}`)], { env, out, err }), 2);
});

test('run: company sin sesión sale 1 aunque el error viaje incrustado', async () => {
    const env = tempEnv();
    const lines = [];
    const fetchImpl = async () =>
        new Response(JSON.stringify({ error: 'No autenticado' }), { status: 401 });
    const code = await run(['company', 'NVDA', '--json'], {
        env, fetchImpl, out: (line) => lines.push(String(line)), err: () => {},
    });
    assert.equal(code, 1);
    assert.match(lines.join('\n'), /No autenticado \(401\)/);
});

test('run: help, comando desconocido y valuation --json con fetch falso', async () => {
    const env = tempEnv();
    const lines = [];
    const out = (line) => lines.push(String(line));
    assert.equal(await run(['--help'], { env, out }), 0);
    assert.match(lines.join('\n'), /gerarai login/);
    assert.equal(await run(['nope'], { env, out, err: () => {} }), 2);

    lines.length = 0;
    const fetchImpl = async () =>
        new Response(JSON.stringify({ NVDA: { precio: 100, margen: 0.2 } }), { status: 200 });
    assert.equal(await run(['valuation', 'nvda', '--json'], { env, out, fetchImpl }), 0);
    assert.deepEqual(JSON.parse(lines.join('\n')), { NVDA: { precio: 100, margen: 0.2 } });

    lines.length = 0;
    assert.equal(await run(['compare', 'NVDA'], { env, out, err: (l) => lines.push(String(l)), fetchImpl }), 2);
    assert.match(lines.join('\n'), /al menos dos/);
});

test('run: doctor sin sesión informa y sale 0 si el servidor responde', async () => {
    const env = tempEnv();
    const lines = [];
    const fetchImpl = async (url) =>
        new Response(
            JSON.stringify(url.endsWith('get-session') ? null : { estado: 'ok', status: 'ok' }),
            { status: 200 },
        );
    const code = await run(['doctor'], { env, out: (l) => lines.push(String(l)), fetchImpl });
    assert.equal(code, 0);
    assert.match(lines.join('\n'), /Sin sesión/);
    process.exitCode = undefined;
});

test('run: con API key, screens/screen/valuation/whoami usan la API v1', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'gerar_live_ab12cd34.secreto' };
    const seen = [];
    const fetchImpl = async (url, init) => {
        seen.push({ url, auth: init.headers.Authorization });
        const path = new URL(url).pathname;
        const payloads = {
            '/api/v1/me': { data: { key: { name: 'test' }, scopes: ['screener:read'] }, meta: {} },
            '/api/v1/screener/screens': {
                data: { screens: [{ id: 7, name: 'Megacaps', active: true }], total: 1 },
                meta: {},
            },
            '/api/v1/screener/screens/7/matches': {
                data: {
                    screen: { id: 7, name: 'Megacaps', last_run_at: '2026-12-15T00:00:00Z' },
                    matches: [{ ticker: 'MSFT', name: 'Microsoft', result: { score: 9 } }],
                    total: 1,
                },
                meta: {},
            },
            '/api/v1/companies/MSFT/valuation': {
                data: {
                    ticker: 'MSFT',
                    currency: 'USD',
                    thesis: { current_price: 500, base_value: 550, expected_value: 540 },
                },
                meta: {},
            },
        };
        return new Response(JSON.stringify(payloads[path] ?? { data: {}, meta: {} }), {
            status: 200,
        });
    };
    const lines = [];
    const out = (line) => lines.push(String(line));
    assert.equal(await run(['whoami', '--json'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /screener:read/);
    lines.length = 0;
    assert.equal(await run(['screens'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /Megacaps/);
    lines.length = 0;
    assert.equal(await run(['screen', '7'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /MSFT/);
    assert.match(lines.join('\n'), /1 resultados/);
    lines.length = 0;
    assert.equal(await run(['valuation', 'MSFT'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /550/);
    assert.ok(seen.every((r) => r.auth === 'Bearer gerar_live_ab12cd34.secreto'));
    assert.ok(seen.every((r) => r.url.includes('/api/v1/')));
    // Sin clave, screens explica cómo crearla en vez de un 401 seco.
    const errs = [];
    assert.equal(
        await run(['screens'], { env: tempEnv(), out, err: (l) => errs.push(String(l)), fetchImpl }),
        1,
    );
    assert.match(errs.join('\n'), /API pública/);
});


test('config: origen base canónico y credenciales guardadas ligadas a su origen', async () => {
    const env = tempEnv();
    saveConfig({
        baseUrl: 'https://gerarai.es', apiKey: 'clave-local', apiKeyOrigin: 'https://gerarai.es',
        sessionCookie: 'sid=cookie-local', sessionOrigin: 'https://gerarai.es',
    }, env);
    assert.equal(normalizeBaseUrl('HTTPS://GERARAI.ES:443/'), 'https://gerarai.es');
    for (const invalid of ['http://fixture.invalid', 'https://fixture.invalid/ruta', 'https://fixture.invalid/?x=1', 'https://nombre:secreto@fixture.invalid', 'https://fixture.invalid/#frag']) {
        assert.throws(() => normalizeBaseUrl(invalid), (error) => /origen HTTPS/.test(error.message) && !error.message.includes('secreto'));
    }
    assert.equal(loadConfig(env, 'https://fixture.invalid').apiKey, null);
    assert.equal(loadConfig(env, 'https://fixture.invalid').sessionCookie, null);
    assert.equal(loadConfig({ ...env, GERARAI_API_KEY: 'clave-explicita' }, 'https://fixture.invalid').apiKey, 'clave-explicita');
    assert.equal(await run(['config', 'set', 'base-url', 'https://fixture.invalid'], { env, out: () => {} }), 0);
    assert.equal(loadConfig(env).apiKey, null);
    assert.equal(loadConfig(env).sessionCookie, null);
    assert.equal(loadConfig(env, 'https://gerarai.es').apiKey, 'clave-local');
    assert.equal(loadConfig(env, 'https://gerarai.es').sessionCookie, 'sid=cookie-local');
});

test('client: exige rutas API canónicas antes de preparar credenciales', async () => {
    let calls = 0;
    const fetchImpl = async () => { calls += 1; throw new Error('prohibido'); };
    const client = createClient({ baseUrl: 'https://gerarai.es', apiKey: 'sintetica' }, { fetchImpl });
    for (const route of ['/health', '/api/', '/api/v1/../health', '/api/%76%31/me', '/api/v1/me#frag']) {
        await assert.rejects(() => client.getJson(route), /Ruta de API no válida/);
    }
    assert.equal(calls, 0);
});

test('client: omite contenido no JSON, detalles de transporte y secretos reflejados', async () => {
    const config = { baseUrl: 'https://gerarai.es', apiKey: 'clave-sintetica', sessionCookie: 'sid=dato:sintetico' };
    const forbidden = /clave-sintetica|dato(?::|%3A)sintetico|password-sintetico|cuerpo-sintetico/;
    const redacted = (message) => (error) => message.test(error.message) && !forbidden.test(`${error.message} ${error.hint}`);
    const withFetch = (fetchImpl) => createClient(config, { fetchImpl });
    const errorClient = withFetch(async () => Response.json({ error: { message: 'Aviso clave-sintetica dato%3Asintetico password-sintetico' } }, { status: 400 }));
    await assert.rejects(() => errorClient.request('/api/auth/sign-in/email', { method: 'POST', body: { password: 'password-sintetico' } }), redacted(/Aviso/));
    const jsonClient = withFetch(async () => Response.json({ data: null, error: 'Aviso clave-sintetica dato:sintetico' }));
    await assert.rejects(() => jsonClient.getJson('/api/home/watchlist'), redacted(/error de sección/));
    const plainClient = withFetch(async () => new Response('cuerpo-sintetico clave-sintetica'));
    await assert.rejects(() => plainClient.getJson('/api/v1/me'), redacted(/no es JSON/));
    const transportClient = withFetch(async () => { throw new Error('clave-sintetica dato:sintetico'); });
    await assert.rejects(() => transportClient.getJson('/api/v1/me'), redacted(/No se pudo conectar/));
});

test('doctor: examina ambas credenciales y no confunde una clave rechazada con ausencia', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'clave-local', GERARAI_SESSION_COOKIE: 'sid=cookie-local' };
    const seen = [];
    const lines = [];
    const fetchImpl = async (url) => {
        const path = new URL(url).pathname;
        seen.push(path);
        if (path === '/api/v1/me') return Response.json({ error: { message: 'Clave rechazada' } }, { status: 401 });
        if (path === '/api/auth/get-session') return Response.json({ user: { email: 'prueba@example.invalid' } });
        return Response.json({ status: 'ok' });
    };
    const code = await run(['doctor'], { env, out: (line) => lines.push(line), fetchImpl });
    process.exitCode = undefined;
    assert.equal(code, 1);
    assert.deepEqual(seen, ['/api/health', '/api/backend-status', '/api/auth/get-session', '/api/v1/me']);
    assert.match(lines.join('\n'), /401/);
    assert.doesNotMatch(lines.join('\n'), /Sin sesión ni API key/);
});


test('config: repara base antigua inválida sin red ni reasignar credenciales antiguas', async () => {
    const env = tempEnv();
    saveConfig({ baseUrl: 'https://fixture.invalid/api', apiKey: 'clave-antigua', sessionCookie: 'sid=cookie-antigua' }, env);
    assert.throws(() => loadConfig(env), /origen HTTPS/);
    assert.equal(loadConfig(env, 'https://gerarai.es').apiKey, null);
    assert.equal(loadConfig(env, 'https://gerarai.es').sessionCookie, null);
    const hits = [];
    const lines = [];
    const fetchImpl = async (url, init) => {
        hits.push({ url, headers: init.headers });
        return Response.json({ status: 'ok' });
    };
    assert.equal(await run(['config', 'set', 'base-url', 'https://gerarai.es/'], { env, fetchImpl, out: (line) => lines.push(line) }), 0);
    assert.equal(hits.length, 0);
    assert.match(lines.join('\n'), /credenciales antiguas sin origen/);
    assert.doesNotMatch(lines.join('\n'), /clave-antigua|cookie-antigua/);
    const file = JSON.parse(readFileSync(env.GERARAI_CONFIG, 'utf8'));
    assert.equal(file.baseUrl, 'https://gerarai.es');
    assert.equal(file.apiKeyOrigin, undefined);
    assert.equal(file.sessionOrigin, undefined);
    assert.equal(loadConfig(env).apiKey, null);
    assert.equal(loadConfig(env).sessionCookie, null);
    assert.equal(await run(['doctor'], { env, fetchImpl, out: () => {} }), 0);
    assert.equal(hits.length, 2);
    assert.ok(hits.every(({ headers }) => !headers.Authorization && !headers.Cookie));
});

test('config: override válido respeta orígenes registrados y la clave nueva no revive la cookie antigua', async () => {
    const env = tempEnv();
    saveConfig({ baseUrl: 'http://fixture.invalid', apiKey: 'clave-ligada', apiKeyOrigin: 'https://gerarai.es', sessionCookie: 'sid=antigua', sessionOrigin: 'dato inválido' }, env);
    assert.equal(loadConfig(env, 'https://gerarai.es').apiKey, 'clave-ligada');
    assert.equal(loadConfig(env, 'https://fixture.invalid').apiKey, null);
    assert.equal(loadConfig(env, 'https://gerarai.es').sessionCookie, null);
    let calls = 0;
    const fetchImpl = async () => { calls += 1; throw new Error('sin red'); };
    assert.equal(await run(['key', 'set', 'clave-nueva', '--base-url', 'https://fixture.invalid'], { env, fetchImpl, out: () => {} }), 0);
    assert.equal(calls, 0);
    assert.equal(loadConfig(env, 'https://fixture.invalid').apiKey, 'clave-nueva');
    assert.equal(loadConfig(env, 'https://gerarai.es').apiKey, null);
    assert.equal(loadConfig(env, 'https://fixture.invalid').sessionCookie, null);
});


test('run: valoración v1 parcial conserva el JSON y devuelve código 1', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'sintetica' };
    const lines = [];
    const fetchImpl = async (url) => new URL(url).pathname.includes('/MSFT/')
        ? Response.json({ data: { ticker: 'MSFT', thesis: { base_value: 500 } }, meta: {} })
        : Response.json({ error: { code: 'forbidden_scope', message: 'Sin permiso' } }, { status: 403 });
    const code = await run(['compare', 'MSFT', 'NVDA', '--json'], { env, fetchImpl, out: (line) => lines.push(line) });
    assert.equal(code, 1);
    const data = JSON.parse(lines.join('\n'));
    assert.equal(data.MSFT.thesis.base_value, 500);
    assert.match(data.NVDA.error, /403.*Sin permiso/);
});

test('run: valoración v1 sin datos por error HTTP no devuelve éxito', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'sintetica' };
    const lines = [];
    const fetchImpl = async () => Response.json({ error: { code: 'unauthorized' } }, { status: 401 });
    const code = await run(['valuation', 'MSFT'], { env, fetchImpl, out: (line) => lines.push(line) });
    assert.equal(code, 1);
    assert.match(lines.join('\n'), /MSFT.*401/);
});


test('run: conserva --version y la valoración por modelo sin tesis de #9400', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'sintetica' };
    const lines = [];
    const out = (value) => lines.push(value);
    assert.equal(await run(['--version'], { env, out }), 0);
    assert.match(lines.join('\n'), /^\d+\.\d+\.\d+$/);
    lines.length = 0;
    const fetchImpl = async () => Response.json({ data: {
        ticker: 'MSFT', model_outputs: [{ scenario: 'central', value_per_share: 331 }],
    }, meta: {} });
    assert.equal(await run(['valuation', 'MSFT'], { env, fetchImpl, out }), 0);
    assert.match(lines.join('\n'), /MSFT.*331/);
});

test('run: propicks usa la API v1 con clave y explica la clave si falta', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'gerar_live_ab12cd34.secreto' };
    const seen = [];
    const lines = [];
    const fetchImpl = async (url) => {
        seen.push(new URL(url).pathname + new URL(url).search);
        return Response.json({ data: {
            run: { id: 9, as_of: '2026-12-15T00:00:00Z', universe_size: 100, shared: true },
            picks: [{ rank: 1, ticker: 'NVDA', name: 'NVIDIA', sector: 'Tech', score: 9.5 }],
            total: 2, returned: 1, shared: true,
        }, meta: {} });
    };
    const out = (line) => lines.push(String(line));
    assert.equal(await run(['propicks', '--limit', '1'], { env, out, fetchImpl }), 0);
    assert.deepEqual(seen, ['/api/v1/propicks?limit=1&offset=0']);
    assert.match(lines.join('\n'), /run #9.*2 aptas de 100.*compartida/);
    assert.match(lines.join('\n'), /NVDA/);
    const errs = [];
    assert.equal(
        await run(['propicks'], { env: tempEnv(), out, err: (l) => errs.push(String(l)), fetchImpl }),
        1,
    );
    assert.match(errs.join('\n'), /research:read/);
});

test('run: community usa la API v1 con community:read y explica la clave si falta', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'gerar_live_ab12.secreto' };
    const seen = [];
    const lines = [];
    const fetchImpl = async (url) => {
        const parsed = new URL(url);
        seen.push(parsed.pathname + parsed.search);
        const data = parsed.pathname.endsWith('/theses')
            ? { items: [{ id: 3, ticker: 'SAN', title: 'Tesis SAN', author: 'luz', visibility: 'public', like_count: 2, comment_count: 1 }] }
            : { id: 3, ticker: 'SAN', title: 'Tesis SAN', author: 'luz', visibility: 'public', summary: 'Resumen', can_read_full: true, content: 'Texto', content_truncated: false };
        return Response.json({ data, meta: {} });
    };
    const out = (line) => lines.push(String(line));
    assert.equal(await run(['community', 'SAN', '--limit', '5'], { env, out, fetchImpl }), 0);
    assert.equal(await run(['community-thesis', '3', '--content'], { env, out, fetchImpl }), 0);
    assert.deepEqual(seen, [
        '/api/v1/community/theses?limit=5&offset=0&query=SAN',
        '/api/v1/community/theses/3?include_content=true',
    ]);
    assert.match(lines.join('\n'), /Tesis SAN/);
    const errs = [];
    assert.equal(
        await run(['community'], { env: tempEnv(), out, err: (l) => errs.push(String(l)), fetchImpl }),
        1,
    );
    assert.match(errs.join('\n'), /community:read/);
});

test('run: watchlist/screen/search paginan con --offset y avisan has_more', async () => {
    const env = { ...tempEnv(), GERARAI_API_KEY: 'gerar_live_test' };
    const seen = [];
    const fetchImpl = async (url) => {
        const parsed = new URL(url);
        seen.push(parsed.pathname + parsed.search);
        const payloads = {
            '/api/v1/watchlist': {
                data: { items: [{ ticker: 'SAN' }], total: 1, has_more: true, next_offset: 26 },
                meta: {},
            },
            '/api/v1/screener/screens/7/matches': {
                data: {
                    screen: { id: 7, name: 'Megacaps', last_run_at: null },
                    matches: [{ ticker: 'MSFT', name: 'Microsoft', result: { score: 9 } }],
                    total: 30, has_more: true, next_offset: 110,
                },
                meta: {},
            },
            '/api/v1/companies': {
                data: { companies: [{ ticker: 'NVDA' }], total: 9, returned: 1, has_more: true, next_offset: 6 },
                meta: {},
            },
        };
        return Response.json(payloads[parsed.pathname] ?? { data: {}, meta: {} });
    };
    const lines = [];
    const out = (line) => lines.push(String(line));
    assert.equal(await run(['watchlist', '--limit', '25', '--offset', '1'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /--offset 26/);
    lines.length = 0;
    assert.equal(await run(['screen', '7', '--limit', '100', '--offset', '10'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /--offset 110/);
    lines.length = 0;
    assert.equal(await run(['search', 'nvidia', '--limit', '5', '--offset', '5'], { env, out, fetchImpl }), 0);
    assert.match(lines.join('\n'), /gerarai search nvidia --limit 5 --offset 6/);
    assert.deepEqual(seen, [
        '/api/v1/watchlist?limit=25&offset=1',
        '/api/v1/screener/screens/7/matches?limit=100&offset=10',
        '/api/v1/companies?query=nvidia&limit=5&offset=5',
    ]);
    // Sin clave, la vista previa de sesión se capa a 24 (pedir 25 caía a 3).
    const seenSession = [];
    const sessionFetch = async (url) => {
        seenSession.push(new URL(url).pathname + new URL(url).search);
        return Response.json({ data: { items: [] }, error: null });
    };
    assert.equal(await run(['watchlist'], { env: tempEnv(), out, fetchImpl: sessionFetch }), 0);
    assert.deepEqual(seenSession, ['/api/home/watchlist?limit=24']);
});

test('run: contrato IA — ayuda JSON, errores JSON y códigos de uso', async () => {
    const env = tempEnv();
    const lines = [];
    const errs = [];
    const out = (line) => lines.push(String(line));
    const err = (line) => errs.push(String(line));
    const noFetch = async () => { throw new Error('sin red en errores de uso'); };

    // Descubrimiento: la ayuda y la versión también son JSON con --json.
    assert.equal(await run(['--json', '--help'], { env, out, err }), 0);
    const help = JSON.parse(lines.join('\n'));
    assert.ok(help.commands.some((c) => c.name === 'valuation'));
    assert.match(help.exit_codes['2'], /uso/);
    lines.length = 0;
    assert.equal(await run(['valuation', '--help', '--json'], { env, out, err }), 0);
    assert.equal(JSON.parse(lines.join('\n')).command, 'valuation');
    lines.length = 0;
    assert.equal(await run(['help', 'valuation'], { env, out, err }), 0);
    assert.match(lines.join('\n'), /gerarai valuation <ticker\.\.\.>/);
    lines.length = 0;
    assert.equal(await run(['--version', '--json'], { env, out, err }), 0);
    assert.match(JSON.parse(lines.join('\n')).version, /^\d+\.\d+\.\d+$/);
    assert.deepEqual(parseArgs(['search', '--', '--json']), { args: ['search', '--json'], flags: {} });
    assert.deepEqual(parseArgs(['-h']), { args: [], flags: { help: true } });

    // Errores de uso: salida 2, objeto JSON en stdout y texto humano en stderr.
    for (const argv of [
        ['nope', '--json'],
        ['constructor', '--json'],
        ['help', 'constructor', '--json'],
        ['portfolio', '--csv', '--json'],
        ['company', 'NVDA', 'MSFT', '--json'],
        ['search', '--limit=', '--json'],
        ['doctor', '--timeout', '0', '--json'],
        ['valuation', '--json'],
        ['news', 'NVDA', '--days', '99', '--json'],
        ['moat', '--csv', '--json'],
        ['--version', '--jsoon', '--json'],
        ['key', 'show', 'extra', '--json'],
        ['config', 'show', 'extra', '--json'],
        ['login', 'a@b.es', '--email', 'c@d.es', '--json'],
        ['moat', '!!!', '--json'],
    ]) {
        lines.length = 0;
        errs.length = 0;
        assert.equal(await run(argv, { env, out, err, fetchImpl: noFetch }), 2, argv.join(' '));
        const parsed = JSON.parse(lines.join('\n'));
        assert.equal(parsed.error.code, 'usage_error', argv.join(' '));
        assert.equal(parsed.error.http_status, null, argv.join(' '));
        assert.ok(errs.length > 0, argv.join(' '));
    }
    errs.length = 0;
    assert.equal(await run(['doctor', '--json=maybe'], { env, out, err, fetchImpl: noFetch }), 2);
    assert.match(errs.join('\n'), /booleana/);

    // key/config también hablan JSON (antes imprimían texto con --json).
    lines.length = 0;
    assert.equal(await run(['key', 'set', 'gerar_live_abcd.secreto', '--json'], { env, out, err }), 0);
    const keySet = JSON.parse(lines.join('\n'));
    assert.equal(keySet.ok, true);
    assert.equal(keySet.format_ok, true);
    assert.doesNotMatch(lines.join('\n'), /secreto/);
    lines.length = 0;
    assert.equal(await run(['key', 'clear', '--json'], { env, out, err }), 0);
    assert.equal(JSON.parse(lines.join('\n')).action, 'clear');
    lines.length = 0;
    assert.equal(await run(['config', 'set', 'base-url', 'https://gerarai.es', '--json'], { env, out, err }), 0);
    assert.equal(JSON.parse(lines.join('\n')).baseUrl, 'https://gerarai.es');

    // Fallo total de search sin clave: error 1, no [] con salida 0.
    lines.length = 0;
    errs.length = 0;
    const unauthorized = async () =>
        new Response(JSON.stringify({ error: 'No autenticado' }), { status: 401 });
    assert.equal(await run(['search', 'nvidia', '--json'], { env: tempEnv(), out, err, fetchImpl: unauthorized }), 1);
    assert.equal(JSON.parse(lines.join('\n')).error.code, 'search_unavailable');

    // Valoración sin datos para el ticker: JSON conservado y salida 1.
    lines.length = 0;
    const empty = async () => new Response(JSON.stringify({}), { status: 200 });
    assert.equal(await run(['valuation', 'NVDA', '--json'], { env: tempEnv(), out, err, fetchImpl: empty }), 1);
    assert.deepEqual(JSON.parse(lines.join('\n')), {});

    // doctor en error no tiñe la siguiente invocación del mismo proceso.
    const flaky = async (url) => url.endsWith('/api/backend-status')
        ? new Response(JSON.stringify({ error: 'caído' }), { status: 500 })
        : new Response(JSON.stringify({ NVDA: { precio: 100 }, estado: 'ok' }), { status: 200 });
    assert.equal(await run(['doctor'], { env: tempEnv(), out: () => {}, err, fetchImpl: flaky }), 1);
    assert.equal(await run(['valuation', 'NVDA', '--json'], { env: tempEnv(), out: () => {}, err, fetchImpl: flaky }), 0);
});
