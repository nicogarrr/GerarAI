import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

// Medido en prod (5-nov-2026): la campana /alerts se prefetcheada en cada
// carga de página autenticada (129 ms en vacío, hasta 3,8 s bajo carga) y la
// barra inferior móvil añade 5 destinos más. IntentLink (intención: hover,
// foco o primer toque) ya existe y usan Sidebar y NavItems; esta guarda fija
// que la campana y la barra móvil también pasan por ahí.

test('la campana de alertas no usa Link plano (prefetch al montar)', () => {
    const header = readFileSync('components/Header.tsx', 'utf8');
    const bell = readFileSync('components/layout/HeaderAlertsLink.tsx', 'utf8');
    assert.match(header, /<HeaderAlertsLink /);
    assert.match(bell, /<IntentLink href="\/alerts"/);
    assert.doesNotMatch(header + bell, /<Link href="\/alerts"/);
});

test('la barra inferior móvil navega solo con IntentLink', () => {
    const bottom = readFileSync('components/layout/BottomNav.tsx', 'utf8');
    assert.doesNotMatch(bottom, /from 'next\/link'/);
    assert.match(bottom, /<IntentLink[\s\S]*?href=\{item\.href\}/);
});

test('el subnav de seccion precarga con intencion, no espera al clic', () => {
    // Fluidez 2026-12-12: SectionNav era el unico nav con prefetch={false}
    // permanente: cada cambio de pestana pagaba el SSR entero tras el clic.
    // IntentLink calienta el destino en hover/foco/toque sin prefetchear
    // todas las pestanas al montar (el amplificador de 32 renders).
    const section = readFileSync('components/layout/SectionNav.tsx', 'utf8');
    assert.doesNotMatch(section, /from 'next\/link'/);
    assert.doesNotMatch(section, /prefetch=\{false\}/);
    assert.match(section, /<IntentLink[\s\S]*?href=\{item\.href\}/);
});
