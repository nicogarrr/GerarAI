import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const bin = fileURLToPath(new URL('../bin/gerarai.mjs', import.meta.url));

async function fixture(t, routes = {}) {
    const dir = await mkdtemp(join(tmpdir(), 'gerarai-cli-test-'));
    const calls = [];
    const key = 'fixture-not-a-real-key';
    const server = createServer((req, res) => {
        calls.push(req.url);
        const [status, body] = routes[req.url] ?? [500, { unexpected_route: true }];
        res.writeHead(status, { 'content-type': 'application/json' });
        res.end(JSON.stringify(body));
    });
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    t.after(async () => {
        await new Promise((resolve) => server.close(resolve));
        await rm(dir, { recursive: true, force: true });
    });
    const env = {
        GERARAI_CONFIG: join(dir, 'config.json'),
        GERARAI_BASE_URL: `http://127.0.0.1:${server.address().port}`,
        GERARAI_API_KEY: key,
    };
    return {
        calls,
        key,
        async run(...args) {
            try {
                return { code: 0, ...await exec(process.execPath, [bin, ...args], { env, timeout: 5000 }) };
            } catch (error) {
                if (typeof error.code !== 'number') throw error;
                return { code: error.code, stdout: error.stdout, stderr: error.stderr };
            }
        },
    };
}

test('standalone CLI gives agents a structured HTTP failure without disclosing credentials', async (t) => {
    const p = await fixture(t, {
        '/api/v1/portfolio': [429, { error: { message: 'espera; fixture-not-a-real-key' } }],
    });
    const result = await p.run('--json', 'portfolio');
    assert.equal(result.code, 1);
    const data = JSON.parse(result.stdout);
    assert.deepEqual(Object.keys(data), ['error']);
    assert.equal(data.error.code, 'rate_limited');
    assert.equal(data.error.http_status, 429);
    assert.match(data.error.hint, /reintenta/);
    assert.match(result.stderr, /Demasiadas peticiones/);
    assert.ok(!`${result.stdout}${result.stderr}`.includes(p.key));
    assert.deepEqual(p.calls, ['/api/v1/portfolio']);
});

test('standalone CLI preserves existing exit codes and human output for bad flags', async (t) => {
    const p = await fixture(t);
    const json = await p.run('search', 'NVDA', '--limit', '--json');
    assert.equal(json.code, 2);
    assert.equal(JSON.parse(json.stdout).error.code, 'usage_error');
    assert.match(json.stderr, /necesita un valor/);
    const human = await p.run('search', 'NVDA', '--limit');
    assert.equal(human.code, 2);
    assert.equal(human.stdout, '');
    assert.equal(human.stderr, json.stderr);
    assert.deepEqual(p.calls, []);
});

test('standalone CLI keeps successful batch data and classifies failures per ticker', async (t) => {
    const expected = { thesis: { current_price: 123.45 }, currency: 'USD' };
    const p = await fixture(t, {
        '/api/v1/companies/NVDA/valuation': [200, { data: expected, meta: { request_id: 'fixture' } }],
        '/api/v1/companies/MSFT/valuation': [403, { error: { message: 'Falta el scope' } }],
    });
    const result = await p.run('valuation', 'NVDA', 'MSFT', '--json');
    assert.equal(result.code, 1);
    const data = JSON.parse(result.stdout);
    assert.deepEqual(data.NVDA, expected);
    assert.match(data.MSFT.error, /Acceso denegado/);
    assert.equal(data.MSFT.error_details.code, 'forbidden');
    assert.equal(data.MSFT.error_details.http_status, 403);
    assert.equal(data.MSFT.error_details.message, data.MSFT.error);
    assert.deepEqual(p.calls.toSorted(), ['/api/v1/companies/MSFT/valuation', '/api/v1/companies/NVDA/valuation']);
});

test('standalone CLI rejects incompatible JSON and CSV before any request', async (t) => {
    const p = await fixture(t);
    const result = await p.run('moat', '--json', '--csv');
    assert.equal(result.code, 2);
    assert.equal(JSON.parse(result.stdout).error.code, 'usage_error');
    assert.deepEqual(p.calls, []);
});
