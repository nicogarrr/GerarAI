import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// #6308: las pastillas ES/EN de la Biblioteca medían 41x44 y 43x44 a 375px (el ancho
// lo daba el texto). Contrato táctil de 44x44 en móvil; en desktop vuelven al tamaño compacto.
const source = readFileSync('components/knowledge/KnowledgeDocumentsFilter.tsx', 'utf8');

describe('KnowledgeDocumentsFilter: zona táctil de las pastillas', () => {
  it('PILL_BASE fija 44px de alto y ancho en móvil y los libera desde sm:', () => {
    const match = source.match(/const PILL_BASE =\s*'([^']+)'/);
    expect(match).not.toBeNull();
    const tokens = (match as RegExpMatchArray)[1].split(/\s+/);
    for (const token of ['min-h-[44px]', 'min-w-11', 'items-center', 'justify-center', 'sm:min-h-8', 'sm:min-w-0']) {
      expect(tokens).toContain(token);
    }
  });
});
