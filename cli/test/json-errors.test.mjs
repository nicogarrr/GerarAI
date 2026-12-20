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

async function fixture(t, routes = {}, { session = false } = {}) {
    const dir = await mkdtemp(join(tmpdir(), 'gerarai-cli-test-'));
    const calls = [];
    const key = 'fixture-not-a-real-key';
    const server = createServer((req, res) => {
        calls.push(req.url);
        const [status, body] = routes[req.url] ?? [500, { unexpected_route: true }];
        const isText = typeof body === 'string';
        res.writeHead(status, { 'content-type': isText ? 'text/markdown' : 'application/json' });
        res.end(isText ? body : JSON.stringify(body));
    });
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    t.after(async () => {
        await new Promise((resolve) => server.close(resolve));
        await rm(dir, { recursive: true, force: true });
    });
    const env = {
        GERARAI_CONFIG: join(dir, 'config.json'),
        GERARAI_BASE_URL: `http://127.0.0.1:${server.address().port}`,
        ...(session ? { GERARAI_SESSION_COOKIE: 'session=fake-only' } : { GERARAI_API_KEY: key }),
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

test('standalone CLI thesis retains provenance, version, confidence and whether text is a fallback', async (t) => {
    const p = await fixture(t, {
        '/api/v1/companies/NVDA/thesis?include_markdown=true': [200, {
            data: {
                version: 3, status: 'published', source: 'GerarAI', markdown: null,
                executive_summary: 'Resumen sintético', scores: { source_coverage: 0.7 },
                scenario_probabilities: { base: 0.6 }, updated_at: '2026-01-03T11:00:00Z',
            },
            meta: { request_id: 'fixture' },
        }],
    });
    const result = await p.run('thesis', 'NVDA', '--json');
    assert.equal(result.code, 0);
    const data = JSON.parse(result.stdout);
    assert.equal(data.ticker, 'NVDA');
    assert.equal(data.markdown, 'Resumen sintético');
    assert.equal(data.text_source, 'executive_summary');
    assert.equal(data.thesis.version, 3);
    assert.equal(data.thesis.source, 'GerarAI');
    assert.equal(data.thesis.updated_at, '2026-01-03T11:00:00Z');
    assert.equal(data.thesis.scores.source_coverage, 0.7);
    assert.deepEqual(data.thesis.scenario_probabilities, { base: 0.6 });
});

test('standalone CLI thesis keeps exact Markdown and does not invent metadata for a session memo', async (t) => {
    const p = await fixture(t, {
        '/api/v1/companies/MSFT/thesis?include_markdown=true': [200, {
            data: { markdown: '# Tesis\n\nCon acentos: análisis.', executive_summary: 'Resumen', version: 4 },
            meta: { request_id: 'fixture' },
        }],
    });
    const result = await p.run('thesis', 'MSFT', '--json');
    assert.equal(result.code, 0);
    const data = JSON.parse(result.stdout);
    assert.deepEqual(data, {
        ticker: 'MSFT',
        markdown: '# Tesis\n\nCon acentos: análisis.',
        text_source: 'thesis_markdown',
        thesis: { executive_summary: 'Resumen', version: 4 },
    });
    assert.equal((await p.run('thesis', 'MSFT')).stdout, '# Tesis\n\nCon acentos: análisis.\n');

    const web = await fixture(t, {
        '/api/thesis-memo/MSFT': [200, '# Memo de sesión'],
    }, { session: true });
    const memo = await web.run('thesis', 'MSFT', '--json');
    assert.equal(memo.code, 0);
    assert.deepEqual(JSON.parse(memo.stdout), {
        ticker: 'MSFT', markdown: '# Memo de sesión', text_source: 'session_memo', thesis: null,
    });
});
