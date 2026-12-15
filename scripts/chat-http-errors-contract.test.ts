/** Actual server action/client; synthetic identity and HTTP fixtures only. */
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
register('./research-client-contract.loader.mjs', import.meta.url);
// @ts-expect-error TS5097: Node strip-types needs explicit extension.
const { chatWithPortfolio } = await import('../lib/actions/brain.actions.ts');
const realFetch = globalThis.fetch;
after(() => { globalThis.fetch = realFetch; });

for (const [status, message] of [
    [429, /demasiadas consultas.*Reinténtalo/i],
    [502, /no está disponible.*Reinténtalo/i],
    [503, /no está disponible.*Reinténtalo/i],
    [504, /tarda más de lo normal.*Reinténtalo/i],
] as const) {
    test(`HTTP ${status} becomes an honest recoverable Spanish result`, async () => {
        globalThis.fetch = (async () => new Response(JSON.stringify({ detail: 'PRIVATE diagnostic' }), {
            status, headers: { 'Content-Type': 'application/json' },
        })) as typeof fetch;
        const result = await chatWithPortfolio('Que es el PER?', 'contract-test-user');
        assert.equal(result.success, false);
        assert.match(result.message, message);
        assert.doesNotMatch(result.message, /PRIVATE|diagnostic|sin datos/i);
        assert.deepEqual(result.citations, []);
    });
}

for (const status of [401, 403, 400, 422]) {
    test(`HTTP ${status} is not hidden by availability fallback`, async () => {
        globalThis.fetch = (async () => new Response(JSON.stringify({ detail: 'Denied' }), {
            status, headers: { 'Content-Type': 'application/json' },
        })) as typeof fetch;
        await assert.rejects(chatWithPortfolio('Que es el PER?', 'contract-test-user'),
            (error: unknown) => !!error && typeof error === 'object' && 'statusCode' in error && error.statusCode === status);
    });
}

test('cuota agotada conocida: fail-fast sin llamar al chat ni al proveedor', async () => {
    let chatCalls = 0;
    globalThis.fetch = (async (input: unknown) => {
        const url = String(input);
        if (url.includes('/api/settings/llm/availability')) {
            return new Response(JSON.stringify({
                feature: 'chat', state: 'paused', can_start: false, reason: 'quota',
                retry_after_seconds: 11 * 86400, resets_at: '2999-12-25T00:00:00Z',
            }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        }
        chatCalls += 1;
        return new Response(JSON.stringify({ answer: 'no debería llegar', blocked: false, proposed_actions: [], sources: [] }),
            { status: 200, headers: { 'Content-Type': 'application/json' } });
    }) as typeof fetch;
    const result = await chatWithPortfolio('Que es el PER?', 'contract-test-user');
    assert.equal(chatCalls, 0);
    assert.equal(result.success, false);
    assert.equal(result.quotaExhausted, true);
    assert.equal(result.quotaResetsAt, '2999-12-25T00:00:00Z');
    assert.match(result.message, /Cuota del proveedor de IA agotada/);
});

test('respaldo disponible: la cuota del proveedor anterior no bloquea el chat', async () => {
    let chatCalls = 0;
    globalThis.fetch = (async (input: unknown) => {
        const url = String(input);
        if (url.includes('/api/settings/llm/availability')) {
            return Response.json({
                feature: 'chat', state: 'degraded', can_start: true, reason: 'fallback',
                retry_after_seconds: 11 * 86400, resets_at: '2999-12-25T00:00:00Z',
            });
        }
        assert.match(url, /\/api\/.*chat/);
        chatCalls += 1;
        return Response.json({ answer: 'Respuesta de prueba', blocked: false, proposed_actions: [], sources: [] });
    }) as typeof fetch;
    const result = await chatWithPortfolio('Que es el PER?', 'contract-test-user');
    assert.equal(chatCalls, 1);
    assert.equal(result.success, true);
    assert.equal(result.quotaExhausted, false);
    assert.equal(result.message, 'Respuesta de prueba');
});
