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

test('el menú lateral y el cajón precargan ramas e hijos solo con intención', () => {
    for (const file of ['components/layout/Sidebar.tsx', 'components/NavItems.tsx']) {
        const nav = readFileSync(file, 'utf8');
        assert.doesNotMatch(nav, /from ['"]next\/link['"]|<Link\b|prefetch=\{false\}/, file);
        assert.match(nav, /<IntentLink\b[^>]*href=\{item\.href\}/, file);
        assert.match(nav, /<IntentLink\b[^>]*href=\{child\.href\}/, file);
    }
});

test('la cache de router cliente reutiliza la ruta dinamica recien vista (30 s)', () => {
    // Sin staleTimes.dynamic, Next 15+ vale 0 s: cada clic del menu,
    // tambien volver a la pantalla de hace 5 s, pide el RSC entero y la
    // pantalla anterior se queda hasta el primer trozo (retardo medido
    // en el retest dd8df1b4). 30 s es el defecto de Next 14; revalidar
    // desde una server action o router.refresh() vacia la cache.
    const config = readFileSync('next.config.ts', 'utf8');
    assert.match(config, /staleTimes:\s*\{\s*dynamic:\s*30\s*\}/);
});

test('IntentLink responde al clic al instante, sin esperar al primer trozo RSC', () => {
    const link = readFileSync('components/layout/IntentLink.tsx', 'utf8');
    assert.match(link, /data-nav-progress/);
    assert.match(link, /data-nav-pending/);
    assert.match(link, /aria-busy/);
    // La precarga sigue siendo solo con intencion: nada de prefetch al montar.
    assert.match(link, /prefetch=\{intent \? true : false\}/);
});
