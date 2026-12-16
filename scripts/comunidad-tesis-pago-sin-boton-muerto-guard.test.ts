/**
 * Guard tesis de pago sin botón muerto (2026-12-16): una tesis de pago
 * que aún no se puede leer no enseña «Comprar (preparado)» —el botón
 * solo devolvía «aún no se cobra nada hasta conectar Stripe»— ni el
 * párrafo de aviso repetido en las dos listas de Comunidad. El precio
 * va en la meta de la tarjeta y el porqué, en la (i).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-tesis-pago-sin-boton-muerto-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('sin botón de compra que no compra; explicación en la (i)', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.doesNotMatch(theses, /checkoutCommunityThesis/);
  assert.doesNotMatch(theses, /communityTheses\.checkout/);
  assert.match(
    theses,
    /visibility === 'paid' && !thesis\.can_read_full[\s\S]*?<InfoTip label=\{t\('research\.communityTheses\.paid'\)\}>[\s\S]*?communityTheses\.paidPrepared/,
  );
  // El aviso ya no es un párrafo en línea sobre cada tarjeta de pago.
  assert.doesNotMatch(theses, /<p className="mt-1 text-sm text-gray-400">\{t\('research\.communityTheses\.paidPrepared'\)\}/);
});

test('la segunda lista de Comunidad no repite el aviso de pago', () => {
  const hub = source('app/(root)/comunidad/page.tsx');
  assert.doesNotMatch(hub, /research\.communityTheses\.paidPrepared/);
  // El precio sigue visible en la meta de la fila.
  assert.match(hub, /knowledge\.paidPrepared/);
});

test('copy de pago sin «preparado», «aún no se cobra» ni Stripe', () => {
  for (const locale of ['es', 'en']) {
    const research = JSON.parse(source(`lib/i18n/messages/${locale}/research.json`));
    assert.equal(research.communityTheses.checkout, undefined);
    assert.doesNotMatch(research.communityTheses.paidPrepared, /preparad|aún no|not charged|Stripe/i);
    const knowledge = JSON.parse(source(`lib/i18n/messages/${locale}/knowledge.json`));
    assert.doesNotMatch(knowledge.paidPrepared, /preparad|aún no|not charged/i);
    assert.match(knowledge.paidPrepared, /\{price\}/);
  }
});
