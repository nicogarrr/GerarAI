/**
 * Guard flujo Comunidad sin ruido (2026-12-16): subir en privado no
 * pide precio ni confirmación, la gestión de la tesis propia va
 * plegada, los contadores a cero no se pintan y comentar usa un
 * área de texto (2.000 caracteres no caben en una línea).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-flujo-sin-ruido-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('precio solo en de pago y confirmación solo al compartir', () => {
  const fields = source('components/research/CommunityThesisVisibilityFields.tsx');
  assert.match(fields, /visibility === 'paid' \? \(/);
  assert.match(fields, /visibility !== 'private' \? \(/);
  assert.match(fields, /name="share_confirm" required/);
  assert.match(fields, /name="price_eur"[\s\S]*?required/);
  // Al resetear tras subir, el estado vuelve a privada sin precio.
  assert.match(fields, /addEventListener\('reset'/);
  const theses = source('components/research/CommunityTheses.tsx');
  // Alta y cambio de visibilidad comparten los mismos campos.
  assert.equal(theses.match(/<CommunityThesisVisibilityFields/g)?.length, 2);
  assert.doesNotMatch(theses, /name="share_confirm"/);
  assert.doesNotMatch(theses, /name="price_eur"/);
});

test('gestión de la tesis propia plegada y sin contadores a cero', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /data-testid="community-thesis-manage"/);
  assert.match(theses, /communityTheses\.manageThesis/);
  assert.match(theses, /\(thesis\.like_count \?\? 0\) > 0/);
  assert.match(theses, /\.filter\(Boolean\)\.join\(' · '\)/);
  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /profile\.followers > 0/);
  assert.doesNotMatch(panel, /profile\.bio \? ' · ' : ''/);
});

test('comentar y descripción con área de texto; adoptar/copia en la (i)', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /<textarea[\s\S]*?name="body"[\s\S]*?rows=\{2\}/);
  assert.match(theses, /adoptForkHelp/);
  const panel = source('components/research/InvestorProfilePanel.tsx');
  assert.match(panel, /<textarea[\s\S]*?maxLength=\{280\}/);
  for (const locale of ['es', 'en']) {
    const research = JSON.parse(
      readFileSync(`lib/i18n/messages/${locale}/research.json`, 'utf8'),
    );
    assert.ok(research.communityTheses.manageThesis);
    assert.ok(research.communityTheses.adoptForkHelp);
    assert.match(research.communityTheses.fileLabel, /15 MB/);
  }
});

test('vacíos con siguiente paso y sin buscador sobre la nada', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  // Sin tesis ni búsqueda activa no se pinta el buscador; el fallo de
  // lectura y el enlace a una tesis que ya no existe tienen salida.
  assert.match(theses, /query\.trim\(\) \|\| \(theses !== null && theses\.length > 0\)/);
  assert.match(theses, /ResearchRetryButton className=\{QUIET\} label=\{t\('common\.actions\.retry'\)\}/);
  assert.match(theses, /selectedId && !selected[\s\S]*?href="\/comunidad#community-theses-title"/);
  const inbox = source('components/research/ThesisSocialInbox.tsx');
  assert.match(inbox, /thesis-social-inbox-unavailable[\s\S]*?ResearchRetryButton/);
  const hub = source('app/(root)/comunidad/page.tsx');
  // Una sola instrucción en la sección tranquila, no hint + pasos.
  assert.doesNotMatch(hub, /hubQuietHint/);
  assert.match(hub, /community-quiet-steps/);
  // La lista de Biblioteca con error ofrece reintentar, no solo subir.
  assert.match(hub, /communityTheses === null \? \(\s*<ResearchRetryButton/);
  const profile = source('app/(root)/comunidad/inversor/[username]/page.tsx');
  // Cartera y tesis vacías: una fila colapsada con siguiente paso.
  assert.match(profile, /data-testid="investor-profile-both-empty"/);
  assert.match(profile, /bothEmpty = portfolioEmpty && thesesEmpty/);
  assert.match(profile, /href="\/settings\/perfil#perfil-inversor"/);
  assert.match(profile, /href="\/comunidad#community-theses-upload"/);
});
