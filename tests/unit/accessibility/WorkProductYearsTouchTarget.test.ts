import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';

// El campo de años de WorkProductDialog usaba el Input compartido (h-10 = 40 px).
describe('WorkProductDialog: campo de años con 44 px en móvil', () => {
    it('el Input wp-years lleva max-sm:min-h-11', () => {
        const src = readFileSync('components/work-products/WorkProductDialog.tsx', 'utf8');
        const m = src.match(/<Input\s+id="wp-years"[\s\S]*?\/>/);
        expect(m).not.toBeNull();
        expect(m![0]).toMatch(/className="[^"]*\bmax-sm:min-h-11\b/);
    });
});
