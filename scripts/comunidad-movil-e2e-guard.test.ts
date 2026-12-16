/**
 * Guard Comunidad movil extremo a extremo (2026-12-15): el alta de tesis
 * va plegada (abierta era media pantalla antes de ver una tesis), los
 * paneles cliente distinguen cargando / no disponible / vacio (antes un
 * fallo se pintaba como vacio y al cargar ya se leia «sin listas»), la
 * bandeja social no desaparece en silencio si el backend falla, ningun
 * texto de la superficie baja de text-sm, los enlaces de titulo son
 * tactiles de 44 px y la jerga «fork/ticker» no llega al usuario.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/comunidad-movil-e2e-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

const SURFACES = [
  'app/(root)/comunidad/page.tsx',
  'app/(root)/comunidad/inversor/[username]/page.tsx',
  'components/research/CommunityTheses.tsx',
  'components/research/CommunityHubJump.tsx',
  'components/research/ThesisSocialInbox.tsx',
  'components/research/InvestorProfilePanel.tsx',
  'components/research/SharedListsPanel.tsx',
];

test('alta de tesis plegada tras resumen tactil, lista visible primero', () => {
  const theses = source('components/research/CommunityTheses.tsx');
  assert.match(theses, /data-testid="community-theses-upload-details"/);
  const detailsAt = theses.indexOf('community-theses-upload-details');
  const formAt = theses.indexOf('action={uploadCommunityThesis}');
  assert.ok(detailsAt > -1 && formAt > detailsAt, 'el formulario vive dentro del details');
  assert.match(theses, /<summary className="flex min-h-11[^"]*">\s*\{t\('research\.communityTheses\.upload'\)\}/);
});

test('cargando, no disponible y vacio son tres estados distintos', () => {
  const investors = source('components/research/InvestorProfilePanel.tsx');
  assert.match(investors, /useState<ProfileSummary\[\] \| null \| undefined>\(undefined\)/);
  assert.match(investors, /data-testid="investor-discover-loading"/);
  assert.match(investors, /discover === null \? \(/);
  assert.match(investors, /research\.investorProfile\.unavailable/);

  const lists = source('components/research/SharedListsPanel.tsx');
  assert.match(lists, /useState<SharedList\[\] \| null \| undefined>\(undefined\)/);
  assert.match(lists, /mine === undefined \? \(/);
  assert.match(lists, /library === null \? \(/);
  // El aviso de error no puede quedar dentro del alta plegada.
  assert.match(lists, /data-testid="shared-lists-notice"/);
  assert.ok(
    lists.indexOf('shared-lists-notice') > lists.indexOf('</details>'),
    'notice fuera del details de alta',
  );

  const inbox = source('components/research/ThesisSocialInbox.tsx');
  assert.match(inbox, /data-testid="thesis-social-inbox-unavailable"/);
  assert.doesNotMatch(inbox, /if \(!overview[^)]*\) \{\s*return null;/);
});

test('sin texto pequeno ni enlaces de titulo bajo 44 px en Comunidad', () => {
  for (const file of SURFACES) {
    assert.doesNotMatch(source(file), /text-xs/, `${file} sin text-xs`);
  }
  const inbox = source('components/research/ThesisSocialInbox.tsx');
  assert.match(inbox, /inline-flex min-h-11 items-center hover:text-teal-200/);
  const page = source('app/(root)/comunidad/page.tsx');
  // Titulo de tesis de Biblioteca tactil y, tras el rediseño de Comunidad
  // vacía (#9869): lista vacía = sección OCULTA (el alta ya va arriba, en
  // Tesis de la comunidad); error = fila colapsada que declara el fallo.
  assert.match(page, /inline-flex min-h-11 min-w-0 items-center font-medium text-gray-100/);
  assert.match(page, /communityTheses\?\.length === 0 \? null/);
  assert.match(page, /communityTheses === null \? t\('ui\.sectionError\.generic'\)/);
});

test('nombres largos parten palabra a 360-390 px con letra grande', () => {
  for (const file of SURFACES.slice(0, 2).concat(SURFACES.slice(2))) {
    if (file.endsWith('CommunityHubJump.tsx')) continue;
    assert.match(source(file), /\[overflow-wrap:anywhere\]/, `${file} parte palabras largas`);
  }
});

test('jerga fuera: ni fork ni ticker como etiqueta visible en es', () => {
  const research = source('lib/i18n/messages/es/research.json');
  assert.doesNotMatch(research, /"hubJumpLabel": "Ticker"/);
  assert.doesNotMatch(research, /Hacer fork|Fork creado|fork\(s\)|Fork de la tesis/);
  const knowledge = source('lib/i18n/messages/es/knowledge.json');
  assert.doesNotMatch(knowledge, /"forkThesis": "Fork"/);
  const social = JSON.parse(source('lib/i18n/messages/es/ui.json')).thesisSocial;
  const { forkedBadge, forkThesis } = JSON.parse(knowledge);
  for (const label of [...Object.values(social), forkedBadge, forkThesis]) {
    // Solo el texto que se ve, no las claves ni el parámetro {forks}.
    assert.doesNotMatch(String(label).replace(/\{\w+\}/g, ''), /\bforks?\b/i);
  }
  assert.match(social.historyRow, /\{forks\}/);
  assert.match(forkedBadge, /\{version\}/);
  // La segunda lista no repite el titulo de la primera.
  assert.doesNotMatch(knowledge, /"communityTheses": "Tesis de la comunidad"/);
});
