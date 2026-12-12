/**
 * A18: Fosos es pestaña del Screener y su URL canónica es /screener/fosos.
 * La vieja /research/moat-ranking (barra Screener, URL Research) queda solo
 * como redirect permanente para marcadores.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/fosos-screener-url-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

describe('fosos vive en /screener/fosos', () => {
  it('la pestaña del screener enlaza a la URL canónica y la deduce activa', () => {
    const tabs = readFileSync('components/screener/ScreenerTabs.tsx', 'utf8');
    assert.match(tabs, /href: '\/screener\/fosos', key: 'fosos'/);
    assert.match(tabs, /pathname === '\/screener\/fosos'/);
    assert.ok(!tabs.includes('/research/moat-ranking'), 'ScreenerTabs no debe enlazar la URL vieja');
  });

  it('la URL vieja es solo un redirect permanente', () => {
    const legacy = readFileSync('app/(root)/research/moat-ranking/page.tsx', 'utf8');
    assert.match(legacy, /permanentRedirect\('\/screener\/fosos'\)/);
    assert.ok(!legacy.includes('MoatRankingTable'), 'la ruta vieja no pinta la tabla');
  });

  it('la página canónica pinta la barra del screener y la tabla', () => {
    const page = readFileSync('app/(root)/screener/fosos/page.tsx', 'utf8');
    assert.match(page, /<ScreenerTabs \/>/);
    assert.match(page, /MoatRankingTable/);
  });
});
