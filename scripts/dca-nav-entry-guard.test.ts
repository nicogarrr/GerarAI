/**
 * /dca daba 404 y buscar «DCA» en la paleta solo devolvía acciones
 * (auditoría 7, hallazgo b): la DCA no tenía entrada visible en ningún
 * sitio. Ahora /dca es un redirect a la subvista «Oportunidades DCA» de
 * /propicks (mismo patrón que /portfolio/riesgo), el catálogo la registra
 * para migas, buscador y subnav, y la página de ProPicks restaura la
 * subvista del ?tab= al cargar en vez de caer siempre a Picks.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/dca-nav-entry-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
// @ts-expect-error TS5097: node strip-types requires the explicit extension.
import { isProPicksTab } from '../lib/propicks/tabs.ts';

const constants = readFileSync('lib/constants.ts', 'utf8');
const propicksPage = readFileSync('app/(root)/propicks/page.tsx', 'utf8');

describe('dca nav entry guard', () => {
  it('/dca existe como redirect a la subvista de ProPicks', () => {
    assert.ok(existsSync('app/(root)/dca/page.tsx'), 'falta app/(root)/dca/page.tsx');
    const dca = readFileSync('app/(root)/dca/page.tsx', 'utf8');
    assert.match(dca, /redirect\('\/propicks\?tab=oportunidades'\)/);
  });

  it('el catálogo registra la DCA para migas, buscador y subnav', () => {
    assert.match(constants, /\{ href: '\/dca', labelKey: 'nav\.items\.oportunidadesDca', icon: PiggyBank, hub: '\/propicks\/estrategias' \}/);
  });

  it('el nombre de la entrada coincide con la subvista en ambos idiomas', () => {
    for (const locale of ['es', 'en']) {
      const area = (name: string) => JSON.parse(readFileSync(`lib/i18n/messages/${locale}/${name}.json`, 'utf8'));
      const label = area('nav').items.oportunidadesDca;
      assert.ok(label, locale);
      assert.equal(label, area('propicks').tabs.dca, locale);
    }
  });

  it('la página de ProPicks restaura la subvista del ?tab= al cargar', () => {
    assert.ok(isProPicksTab('oportunidades'));
    assert.ok(isProPicksTab('paper'));
    assert.ok(!isProPicksTab('bogus'));
    assert.ok(!isProPicksTab(['oportunidades', 'paper']));
    assert.match(propicksPage, /initialTab = isProPicksTab\(tab\)/);
    assert.match(propicksPage, /initialTab=\{initialTab\}/);
  });
});
