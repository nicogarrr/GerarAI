import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { CliError, createClient, httpError, sessionCookieFromHeaders, unwrapSection } from '../src/client.mjs';
import { configPath, loadConfig, maskSecret, saveConfig } from '../src/config.mjs';
import { cellText, findRows, renderKeyValues, renderTable } from '../src/format.mjs';
import { parseArgs, run } from '../src/main.mjs';

function tempEnv() {
    const dir = mkdtempSync(join(tmpdir(), 'gerarai-cli-'));
    return { GERARAI_CONFIG: join(dir, 'config.json') };
}

test('config: ruta XDG, guardado 0600, env manda sobre fichero', () => {
    assert.equal(configPath({ XDG_CONFIG_HOME: '/x' }), '/x/gerarai/config.json');
    const env = tempEnv();
    saveConfig({ apiKey: 'secreta1234', email: 'a@b.es' }, env);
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
    assert.match(httpError(429, '', '/x').message, /429/);
    assert.match(httpError(500, 'fallo', '/x').hint, /doctor/);
});

test('client: cabeceras de sesión y API key, JSON y 401', async () => {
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
    assert.deepEqual(await client.getJson('/api/health'), { ok: true });
    assert.equal(seen[0].init.headers.Cookie, 's=1');
    assert.equal(seen[0].init.headers.Authorization, 'Bearer k123');
    assert.equal(seen[0].init.headers['X-API-Key'], 'k123');
    await assert.rejects(() => client.getJson('/api/home/portfolio'), /No autenticado/);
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
    assert.equal(await run(['compare', 'NVDA'], { env, out, err: (l) => lines.push(String(l)), fetchImpl }), 1);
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
