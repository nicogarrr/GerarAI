// Guard: la deuda de margen visible y etiquetada, SIN aviso ámbar.
// #8830 (commit b67a9fc4, «Amarillo fuera de todas las pantallas: avisos
// neutros», carril UX): los avisos no accionables van en gris; los tokens
// amber-* están neutralizados globalmente. Contrato vigente: deuda >0 en
// gris secundario (text-gray-400), cero en tinta normal (text-gray-100),
// siempre con su etiqueta y separada de la caja cuando hay desglose.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const SRC = readFileSync('components/portfolio/PortfolioValueBreakdown.tsx', 'utf8');

test('deuda de margen visible, etiquetada y sin ámbar', () => {
    assert.ok(SRC.includes("marginDebt > 0 ? 'text-gray-400' : 'text-gray-100'"), 'deuda >0 en gris secundario, cero en tinta normal');
    assert.ok(SRC.includes("ti('portfolio.breakdown.marginDebt')"), 'etiqueta «Deuda de margen» presente');
    assert.ok(SRC.includes('marginDebt !== undefined'), 'caja y deuda separadas cuando hay desglose');
    assert.ok(!SRC.includes('text-amber-300'), 'sin ámbar: avisos neutros (#8830)');
});
