import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('scroll and underlying page content cannot hide the mobile Cerebro entry', () => {
  const brain = readFileSync('components/brain/GlobalBrain.tsx', 'utf8') + '\n' + readFileSync('components/brain/GlobalBrainPanel.tsx', 'utf8');
  const nav = readFileSync('components/layout/BottomNav.tsx', 'utf8');
  const layout = readFileSync('app/(root)/layout.tsx', 'utf8');
  const headerBrain = readFileSync('components/brain/HeaderBrainButton.tsx', 'utf8');
  assert.ok(!brain.includes('fabScrollHidden'));
  assert.ok(!brain.includes('fabLegendBlocked'));
  assert.ok(!nav.includes('opacity-0'));
  // #1805: el Cerebro era una celda min-h-14 de la barra; #7298 lo mueve a boton
  // propio en la cabecera movil (HeaderBrainButton, siempre visible, sin scroll
  // que lo oculte); el hueco del contenido baja a 4.5rem.
  assert.ok(nav.includes('min-h-14'));
  assert.ok(headerBrain.includes("from '@/lib/brain/open-brain'"));
  assert.ok(headerBrain.includes("onClick={() => openBrain()}"));
  assert.ok(!headerBrain.includes('dispatchEvent'), 'no perder aperturas antes de montar el listener');
  // El hueco del contenido bajo la barra se centraliza en la variable CSS
  // --bottom-nav-clearance (layout + barra comparten la misma fuente).
  assert.ok(layout.includes('pb-[var(--bottom-nav-clearance)]'));
});
