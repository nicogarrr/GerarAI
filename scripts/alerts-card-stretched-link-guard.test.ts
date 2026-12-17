/**
 * Guard F300-extensión: la tarjeta de alerta del inicio es navegable ENTERA
 * con el patrón de enlace estirado: UN solo enlace primario estirado
 * (after:absolute after:inset-0 sobre la tarjeta relative), el CTA
 * secundario por encima (relative z-10) con su propio destino, sin enlaces
 * anidados ni roles duplicados. El destino principal lo decide
 * alertCardDestination: en noticias pendientes se lee primero la fuente;
 * en las demás prima la investigación del ticker si lo hay.
 * Desde #8300 el destino del ticker es la tarjeta decidible de
 * «Qué ha cambiado» (?view=fuentes#cambios, o #thesis-alert-<id> con id),
 * no la vista de tesis a secas: aterrizar sin botones de decisión era el fallo.
 * Ejecución: node --experimental-strip-types --test scripts/alerts-card-stretched-link-guard.test.ts
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { alertCardDestination, alertThesisHref } from '../lib/alerts/card-destination.ts';

void test('el destino principal prioriza la investigación del ticker', () => {
    assert.deepEqual(
        alertCardDestination({ ticker: 'AAPL', sourceUrl: 'https://sec.gov/x' }),
        { href: '/research/AAPL?view=fuentes#cambios', external: false },
    );
    assert.deepEqual(
        alertCardDestination({ ticker: null, sourceUrl: 'https://sec.gov/x' }),
        { href: 'https://sec.gov/x', external: true },
    );
    assert.equal(alertCardDestination({ ticker: null, sourceUrl: null }), null);
    for (const sourceUrl of ['/filing', '//example.test/filing', 'mailto:filings@example.test', 'not a URL']) {
        assert.equal(alertCardDestination({ ticker: null, sourceUrl }), null, sourceUrl);
    }
    assert.equal(alertCardDestination({}), null);
});

void test('la tarjeta estira exactamente un enlace y protege el secundario', () => {
    const source: string = readFileSync(new URL('../components/PersonalizedOverview.tsx', import.meta.url), 'utf8');
    const cardsStart = source.indexOf('cardTriggered.map');
    assert.ok(cardsStart > -1);
    const cardsEnd = source.indexOf('})}', source.indexOf('</article>', cardsStart));
    const block = source.slice(cardsStart, cardsEnd);

    // Tarjeta clickable: relative + affordance de hover solo cuando hay destino.
    assert.match(block, /alertCardDestination\(item\)/);
    assert.match(block, /destination \? 'relative border-gray-700\/50 bg-surface-2 transition-colors hover:border-teal-700\/60 hover:bg-surface-1'/);

    // Los dos enlaces se intercambian el área estirada, nunca la comparten.
    assert.match(block, /const primary = "after:absolute after:inset-0/);
    assert.match(block, /const secondary = 'relative z-10'/);
    assert.match(block, /const sourceFirst = pending \|\| !item\.ticker/);
    assert.match(block, /sourceFirst \? .*secondary.* : .*primary/);
    assert.match(block, /sourceFirst \? primary : secondary/);

    // Sin roles ni handlers que dupliquen la navegación del enlace real.
    assert.ok(!block.includes('role="link"'), 'sin role=link duplicado: el enlace estirado ya es el control');
    assert.ok(!block.includes('onClick'), 'sin onClick de navegación: el enlace estirado basta');
});

console.log('alerts-card-stretched-link-guard: ok');

void test('varias clases de acciones ("LEN, LEN.B") enlazan a la primera ficha, sin coma ni espacio', () => {
    assert.equal(alertThesisHref('LEN, LEN.B'), '/research/LEN?view=fuentes#cambios');
    assert.equal(alertThesisHref('BRK.B'), '/research/BRK.B?view=fuentes#cambios');
    // Con id de alerta el ancla salta a su suceso en «Qué ha cambiado» (#8300).
    assert.equal(alertThesisHref('AAPL', 42), '/research/AAPL?view=fuentes#thesis-alert-42');
    for (const ticker of ['BRK/B', 'BRK%2FB', 'BRK%252FB']) {
        assert.equal(alertThesisHref(ticker, 42), '/research/BRK%2FB?view=fuentes#thesis-alert-42', ticker);
    }
    assert.deepEqual(
        alertCardDestination({ ticker: 'LEN, LEN.B', sourceUrl: null }),
        { href: '/research/LEN?view=fuentes#cambios', external: false },
    );
});
