import { describe, expect, it } from 'vitest';
import { groupPrinciples, groupedPrincipleCount } from '@/lib/knowledge/principle-groups';

const p = (id: number, semantic: number | null = null, canonical: number | null = null) => ({
  id,
  semantic_duplicate_of_id: semantic,
  canonical_principle_id: canonical,
});

describe('groupPrinciples (cola de revisión sin ruido de duplicados)', () => {
  it('pliega duplicados marcados bajo su canónico sin perder a nadie', () => {
    const page = [p(10), p(11, 10, 10), p(12, 10, 10), p(20)];
    const groups = groupPrinciples(page);
    expect(groups).toHaveLength(2);
    expect(groups[0].representative.id).toBe(10);
    expect(groups[0].folded.map((item) => item.id)).toEqual([11, 12]);
    expect(groups[0].canonicalId).toBe(10);
    expect(groups[1].canonicalId).toBeNull();
    // Contable: representantes + plegados = página recibida, nada oculto.
    expect(groupedPrincipleCount(groups)).toBe(page.length);
  });

  it('el canónico que llega tras sus duplicados pasa a representante', () => {
    const groups = groupPrinciples([p(11, 10, 10), p(12, 10), p(10)]);
    expect(groups).toHaveLength(1);
    expect(groups[0].representative.id).toBe(10);
    expect(groups[0].folded.map((item) => item.id).sort()).toEqual([11, 12]);
    expect(groupedPrincipleCount(groups)).toBe(3);
  });

  it('duplicado cuyo canónico no está en la página no inventa grupo vacío', () => {
    const groups = groupPrinciples([p(11, 99, 99), p(20)]);
    expect(groups).toHaveLength(2);
    expect(groups[0].folded).toEqual([]);
    expect(groups[0].canonicalId).toBeNull();
    expect(groupedPrincipleCount(groups)).toBe(2);
  });

  it('sin duplicados marcados, cada principio es su propia tarjeta', () => {
    const groups = groupPrinciples([p(1), p(2), p(3)]);
    expect(groups.map((group) => group.representative.id)).toEqual([1, 2, 3]);
    expect(groups.every((group) => group.folded.length === 0)).toBe(true);
  });
});
