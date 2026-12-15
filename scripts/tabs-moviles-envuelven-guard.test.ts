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
    // Ficha: índice fijo (sticky) también en móvil, pestañas de 48 px que
    // reparten el ancho sin scroll horizontal ni etiquetas recortadas
    // (prueba 50 años: antes sticky solo en escritorio y texto de 13 px).
    assert.ok(RESEARCH.includes('sticky top-[var(--shell-top)]'), 'ficha: índice fijo en móvil y escritorio');
    assert.ok(!RESEARCH.includes('overflow-x-auto'), 'ficha: sin scroll horizontal');
    assert.ok(RESEARCH.includes('min-h-12 flex-1'), 'ficha: pestañas de 48 px que reparten el ancho');
    assert.ok(RESEARCH.includes('data-testid="company-navigation"'), 'ficha: una sola navegación');
});
