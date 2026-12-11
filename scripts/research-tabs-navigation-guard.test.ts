/**
 * Pestañas de la ficha que no responden al clic (auditoría 6, hallazgo 2):
 * con el backend caído o lento la navegación suave a otra vista no se
 * confirmaba nunca y el clic parecía no hacer nada (solo el punto de 1,5 px
 * del LinkPendingIndicator; la URL no cambiaba). Ahora la fila de pestañas
 * vigila la navegación: si a los 10 s la URL sigue sin ser la destino, se
 * muestra el aviso con un ancla nativa a la misma vista (carga completa, la
 * vía que sí funciona con la URL directa ?view=).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/research-tabs-navigation-guard.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const navigation = readFileSync('components/research/CompanyNavigation.tsx', 'utf8');
const tabs = readFileSync('components/research/CompanyNavigationTabs.tsx', 'utf8');

describe('research tabs navigation guard', () => {
  it('la fila de pestañas es un componente cliente con vigilancia de navegación', () => {
    assert.match(tabs, /'use client';/);
    assert.match(tabs, /STALLED_NAVIGATION_MS = 10_000/);
    assert.match(tabs, /setTimeout\(\(\) => \{/);
  });

  it('el atasco se detecta comparando la URL con la destino y se limpia al confirmar', () => {
    assert.match(tabs, /window\.location\.pathname/);
    assert.match(tabs, /onNavigate=\{/);
    assert.match(tabs, /id: \+\+nextAttemptId\.current/);
    assert.match(tabs, /setStalledHref\(attempt\.href\)/);
    assert.match(tabs, /setAttempt\(null\)/);
  });

  it('el aviso ofrece la carga completa de la misma vista', () => {
    assert.match(tabs, /ui\.system\.navigationStillPending/);
    assert.match(tabs, /<a className="[^"]*" href=\{stalledTab\.href\}>/);
  });

  it('la navegación de servidor delega en la fila cliente con las etiquetas traducidas', () => {
    assert.match(navigation, /<CompanyNavigationTabs/);
    assert.match(navigation, /tabHref\(ticker, tab\.key\)/);
  });
});
