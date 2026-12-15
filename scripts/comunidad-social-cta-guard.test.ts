/**
 * Guard social (2026-12-15): desde Comunidad se llega a compartir la
 * cartera (el interruptor vivia solo en Ajustes y el vacio de descubrir
 * decia «abrelo» sin enlace), el CTA promete solo simbolos y pesos sin
 * importes, y el autor de un mensaje del foro enlaza a su perfil para
 * poder seguirle desde ahi.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-social-cta-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('CTA compartir cartera en Comunidad lleva al interruptor de Ajustes', () => {
  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /data-testid="share-portfolio-cta"/);
  assert.match(panel, /href="\/settings\/perfil#perfil-inversor"/);
  assert.match(panel, /research\.investorProfile\.shareCta/);
  assert.match(panel, /research\.investorProfile\.shareNote/);
  // El ancla destino existe en Ajustes.
  assert.match(
    source('app/(root)/settings/perfil/page.tsx'),
    /id="perfil-inversor"/,
  );
});

test('el CTA dice simbolos y pesos sin importes en es y en', () => {
  const es = JSON.parse(source('lib/i18n/messages/es/research.json'));
  const en = JSON.parse(source('lib/i18n/messages/en/research.json'));
  assert.match(es.investorProfile.shareCta, /símbolos y pesos, sin importes/);
  assert.match(es.investorProfile.shareNote, /nunca importes ni cantidades/);
  assert.match(en.investorProfile.shareCta, /symbols and weights, no amounts/);
  assert.match(en.investorProfile.shareNote, /never amounts or quantities/);
});

test('autor del foro enlaza a su perfil inversor tactil', () => {
  const forum = source('components/research/CompanyForum.tsx');
  assert.match(forum, /investorProfileHref\(post\.author\)/);
  assert.match(forum, /min-h-11 items-center hover:text-teal-200/);
});
