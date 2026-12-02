import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const src = (path: string) => readFileSync(path, 'utf8');

describe('#6252 guardas estructurales: badge de cuellos compartidos y orden móvil decision-first', () => {
  it('cuellos: la insignia compartida solo sale con scope === shared', () => {
    const page = src('app/(root)/cuellos/page.tsx');
    expect(page).toMatch(/const isShared = \(bottlenecks as \{ scope\?: 'tenant' \| 'shared' \}\)\.scope === 'shared';/);
    expect(page).toMatch(/\{isShared \? \(\s*<Badge[^>]*data-testid="bottlenecks-shared-badge"[^>]*>\s*\{t\('bottlenecks\.page\.sharedBadge'\)\}\s*<\/Badge>\s*\) : null\}/);
    expect(page).toMatch(/\{isShared \? <p [^>]*>\{t\('bottlenecks\.page\.sharedHint'\)\}<\/p> : null\}/);
    // la insignia y la pista son las únicas dependencias de isShared
    expect((page.match(/isShared/g) || []).length).toBe(3);
  });

  it('ficha: la decisión va primero en móvil solo cuando hay tesis y vuelve al orden normal en xl', () => {
    const page = src('app/(root)/research/[ticker]/page.tsx');
    expect(page).toMatch(/const mobileDecisionFirst = Boolean\(snapshot\.latest_thesis\);/);
    // columna lateral (QuickGlance): detrás de la decisión si hay tesis
    expect(page).toMatch(/className=\{`min-w-0 \$\{mobileDecisionFirst \? 'order-2' : 'order-1'\} xl:order-2`\}/);
    // columna principal (decisión): primera si hay tesis
    expect(page).toMatch(/className=\{`min-w-0 space-y-6 \$\{mobileDecisionFirst \? 'order-1' : 'order-2'\} xl:order-1`\}/);
    expect((page.match(/mobileDecisionFirst/g) || []).length).toBe(3);
  });
});
