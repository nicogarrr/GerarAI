import { readFileSync } from 'node:fs';

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Explained } from '@/components/ui/explained';
import { MethodologyDisclosure } from '@/components/ui/methodology-disclosure';

// Una sola viñeta explicativa en toda la app: la (i) de InfoTip.
// Antes convivían la (i) junto al título y el (?) de Explained,
// MethodologyDisclosure y GlossaryTerm (p. ej. en ProPicks, las dos
// a la vez). El (?) queda solo para el destino Ayuda de la navegación.
describe('viñeta (i) única', () => {
    it('Explained («Cómo leer…») pinta la (i), no el (?)', () => {
        const { container } = render(<Explained explanation="Detalle">Cómo leer ProPicks</Explained>);
        expect(screen.getByRole('button', { name: /Cómo leer ProPicks/ })).toBeInTheDocument();
        expect(container.querySelector('.lucide-info')).not.toBeNull();
        expect(container.querySelector('.lucide-circle-help')).toBeNull();
    });

    it('MethodologyDisclosure pinta la (i), no el (?)', () => {
        const { container } = render(<MethodologyDisclosure>Contenido</MethodologyDisclosure>);
        expect(container.querySelector('.lucide-info')).not.toBeNull();
        expect(container.querySelector('.lucide-circle-help')).toBeNull();
    });

    it('ningún componente explicativo importa el (?)', () => {
        for (const path of [
            'components/ui/info-tip.tsx',
            'components/ui/explained.tsx',
            'components/ui/methodology-disclosure.tsx',
            'components/GlossaryTerm.tsx',
            'components/research/FundamentalModelPanels.tsx',
        ]) {
            const src = readFileSync(path, 'utf8');
            expect(src, path).not.toContain('CircleHelp');
            expect(src, path).not.toContain('HelpCircle');
            expect(src, path).toContain('Info');
        }
    });
});
