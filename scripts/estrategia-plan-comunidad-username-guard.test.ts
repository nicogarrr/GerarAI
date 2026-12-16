/**
 * Frente Estrategia/Plan/Comunidad/username: veredicto visible y en
 * lenguaje llano (nunca el slug del motor), vacío de Plan con salidas de
 * descubrimiento, un solo aviso de username en Comunidad, CTA pública
 * según sesión y título de Aprender sin duplicar la pestaña activa.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/estrategia-plan-comunidad-username-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (p: string) => readFileSync(p, 'utf8');
const estrategias = read('app/(root)/propicks/estrategias/page.tsx');
const card = read('components/strategyLab/StrategyAuditCard.tsx');
const plan = read('components/plan/PlanView.tsx');
const comunidad = read('app/(root)/comunidad/page.tsx');
const shared = read('components/research/SharedListsPanel.tsx');
const metodologia = read('app/(public)/metodologia/page.tsx');
const estado = read('app/(public)/estado/page.tsx');
const aprender = read('app/(root)/inversores/aprender/page.tsx');
const tabs = read('components/knowledge/KnowledgeHubTabs.tsx');

describe('estrategia: veredicto visible, sin slug crudo', () => {
  it('la comparación muestra el veredicto fuera del detalle plegado', () => {
    assert.match(estrategias, /data-testid="strategy-verdict-visible"/);
    assert.match(estrategias, /strategyVerdictKey\(a\.verdict\)/);
    assert.doesNotMatch(card, /verdict: audit\.verdict/);
  });
  it('conteos con separador de miles según idioma', () => {
    assert.match(estrategias, /strategies: f\.formatNumber\(latest\.length\)/);
    assert.match(comunidad, /fmt\.formatNumber\(activity\.posts_30d\)/);
    assert.match(card, /f\.formatNumber\(audit\.variants\)/);
  });
  it('copy es/en de cada veredicto del motor', () => {
    for (const loc of ['es', 'en']) {
      const audit = JSON.parse(read(`lib/i18n/messages/${loc}/propicks.json`)).audit;
      assert.ok(audit.colVerdict);
      assert.deepEqual(Object.keys(audit.verdictValue).sort(),
        ['ajustadoAlPasado', 'dudoso', 'noCalculable', 'sinSenal']);
    }
  });
});

describe('plan y comunidad: vacío con siguiente paso, username una vez', () => {
  it('sin plan hay descubrimiento además de DCA y previsión', () => {
    assert.match(plan, /href="\/watchlist"/);
    assert.match(plan, /href="\/discover"/);
  });
  it('comunidad no repite el aviso de username', () => {
    assert.doesNotMatch(comunidad, /research\.forum\.usernameHint/);
    assert.doesNotMatch(shared, /research\.forum\.usernameHint/);
    assert.match(shared, /sharedLists\.usernameNeeded/);
    assert.match(comunidad, /id="community-username"/);
  });
});

describe('públicas y aprender', () => {
  it('metodología y estado no ofrecen crear cuenta con sesión', () => {
    assert.match(metodologia, /isPublicSignedIn/);
    assert.match(metodologia, /signedInTitle/);
    // #9614: /estado quedo deliberadamente agnostica de sesion (sin CTA
    // personalizado); el invariante es que nunca ofrezca crear cuenta.
    assert.doesNotMatch(estado, /isPublicSignedIn/);
    assert.doesNotMatch(estado, /\/sign-up/);
  });
  it('aprender no duplica el título de la pestaña activa', () => {
    assert.match(aprender, /<h1 className="sr-only">/);
    assert.match(tabs, /knowledge\.tabsAria/);
  });
});
