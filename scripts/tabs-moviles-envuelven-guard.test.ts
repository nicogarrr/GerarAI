// Las tiras móviles conservan una fila desplazable, sin cortar palabras y
// con una señal de que hay más pestañas fuera de la vista.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const KNOWLEDGE = readFileSync('components/knowledge/KnowledgeHubTabs.tsx', 'utf8');
const PROPICKS = readFileSync('components/proPicks/ProPicksTabs.tsx', 'utf8');
const RESEARCH = readFileSync('components/research/CompanyNavigationTabs.tsx', 'utf8');

test('Biblioteca, ProPicks y ficha mantienen una fila desplazable en móvil', () => {
    assert.match(KNOWLEDGE, /scroll-affordance-x[^"]*flex-nowrap[^"]*overflow-x-auto/);
    assert.match(KNOWLEDGE, /shrink-0 snap-start/);
    // Patron unico 8397: ProPicks usa el TabsList compartido (una fila,
    // scroll con indicio, activa visible); ya no envuelve a dos filas.
    assert.ok(PROPICKS.includes('<TabsList'), 'ProPicks usa el TabsList compartido');
    assert.ok(!(PROPICKS.match(/<TabsList[\s\S]*?<\/TabsList>/)?.[0] ?? '').includes('flex-wrap'), 'TabsList sin wrap: una sola fila con scroll e indicio');
    // Ficha (#8346, «pestañas en una fila»): UNA fila de seis pestañas que se
    // desliza en horizontal en móvil (scroll nativo con fade de pista), sin
    // cortar palabras (whitespace-nowrap + shrink-0 en cada pestaña).
    assert.ok(RESEARCH.includes('flex flex-nowrap'), 'ficha: una sola fila de pestañas');
    assert.ok(RESEARCH.includes('overflow-x-auto'), 'ficha: la fila se desliza en móvil');
    assert.ok(RESEARCH.includes('[mask-image:linear-gradient(to_right'), 'ficha: fade que avisa de más pestañas');
    assert.ok(RESEARCH.includes('whitespace-nowrap') && RESEARCH.includes('shrink-0'), 'ficha: ninguna pestaña se corta');
    assert.ok(RESEARCH.includes('data-testid="company-navigation"'), 'ficha: una sola navegación');
});
