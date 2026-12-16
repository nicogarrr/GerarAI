/**
 * Guard ruido/pulido de páginas públicas (2026-12-16).
 *
 * - La demo de la portada respeta el idioma: el camino principiante y la
 *   vista previa enlazan a `publicDemoPath(locale)`, no a `/ejemplo` fijo
 *   (un visitante en inglés aterrizaba en la ficha en español), y el hero
 *   no repite un tercer enlace a la misma demo.
 * - /ejemplo no pinta una sección con solo el título y la (i): lo que el
 *   ejemplo no muestra vive en la (i) de Fuentes.
 * - /developers declara su propio padding: sin él el texto tocaba los
 *   bordes en móvil (el layout público no aporta hueco horizontal).
 * - Privacidad/Términos viven solo en el pie, no duplicados en cabecera.
 * - El cuerpo de /metodologia se lee a 16px, no a 14px.
 *
 * Ejecucion: node --experimental-strip-types --test scripts/publicas-ruido-guard.test.ts
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const source = (p: string) => readFileSync(p, 'utf8');

test('la demo de la portada va en el idioma del visitante y sin enlace repetido', () => {
  const landing = source('components/landing/PublicLanding.tsx');
  assert.doesNotMatch(landing, /href="\/ejemplo"/);
  assert.match(landing, /<LocaleBoundaryLink href=\{demoPath\}/);
  assert.doesNotMatch(landing, /landing\.hero\.ctaDemo/);
  const preview = source('components/landing/LandingResearchPreview.tsx');
  assert.doesNotMatch(preview, /href="\/ejemplo"/);
  assert.match(preview, /href=\{publicDemoPath\(locale\)\}/);
});

test('/ejemplo no deja una sección vacía de solo título e (i)', () => {
  const ejemplo = source('app/(public)/ejemplo/page.tsx');
  assert.doesNotMatch(ejemplo, /aria-label=\{t\('landing\.demoExample\.unavailableTitle'\)\}/);
  assert.match(ejemplo, /<InfoTip label=\{t\('landing\.demoExample\.unavailableTitle'\)\}>/);
});

test('/developers declara padding propio para móvil', () => {
  const developers = source('app/(public)/developers/page.tsx');
  assert.match(developers, /max-w-4xl flex-col gap-4 px-4 py-8/);
});

test('privacidad y términos solo en el pie público', () => {
  const layout = source('app/(public)/layout.tsx');
  const nav = layout.slice(layout.indexOf('const navLinks'), layout.indexOf('const footerLinks'));
  assert.doesNotMatch(nav, /\/privacidad|\/terminos/);
  const footer = layout.slice(layout.indexOf('const footerLinks'));
  assert.match(footer, /\/privacidad/);
  assert.match(footer, /\/terminos/);
  assert.match(footer, /\/cookies/);
});

test('el cuerpo de metodología se lee a 16px', () => {
  const metodologia = source('app/(public)/metodologia/page.tsx');
  assert.doesNotMatch(metodologia, /text-sm leading-6/);
});
