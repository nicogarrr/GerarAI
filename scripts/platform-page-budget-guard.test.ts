import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Pin del mutante latente M7 (auditoría de #6635): la cota del reintento
// tras timeout solo es válida mientras PLATFORM_PAGE_BUDGET_MS coincida con
// el maxDuration efectivo de las páginas de (root). Ese maxDuration lo fija
// el export del layout (la configuración de código tiene prioridad sobre
// vercel.json; docs/chat-timeout-qa.md). Si alguien cambia uno sin el otro,
// este guard rompe antes de que un caller con timeout alto se pase del
// presupuesto real y Vercel devuelva un 504 crudo.
const client = readFileSync('lib/research/client.ts', 'utf8');
const rootLayout = readFileSync('app/(root)/layout.tsx', 'utf8');

function constanteMs(source: string, name: string): number {
    const match = source.match(new RegExp(`${name} = ([0-9_]+)`));
    assert.ok(match, `no se encontró ${name}`);
    return Number(match[1].replaceAll('_', ''));
}

test('PLATFORM_PAGE_BUDGET_MS existe y es 60 s', () => {
    assert.equal(constanteMs(client, 'PLATFORM_PAGE_BUDGET_MS'), 60_000);
});

test('el layout de (root) exporta maxDuration=60, el presupuesto que la cota asume', () => {
    assert.equal(constanteMs(rootLayout, 'maxDuration'), 60);
});

test('la cota del reintento descuenta el presupuesto de página', () => {
    assert.match(client, /PLATFORM_PAGE_BUDGET_MS - timeoutMs - TIMEOUT_RETRY_BACKOFF_MS/);
});
