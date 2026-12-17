/**
 * Nivel efectivo en navegacion movil y glosario (auditoria 2026-12-15:
 * principiante 3/10, persona de 50 poco movil 4/10). El nivel ya cambiaba
 * Inicio y la ficha, pero la barra inferior truncaba «Investigacion»,
 * los iconos eran pequenos y pegados en los tres niveles y el termino de
 * glosario era texto corrido con una (i) de 12 px imposible de acertar.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
    usePathname: () => '/inicio',
    useSearchParams: () => new URLSearchParams(),
}));

import BottomNav from '@/components/layout/BottomNav';
import NavItems from '@/components/NavItems';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

function renderWithMode(mode: ExperienceMode, node: React.ReactNode) {
    return render(<ExperienceModeProvider mode={mode}>{node}</ExperienceModeProvider>);
}

describe('BottomNav por nivel', () => {
    it('la etiqueta corta cabe entera y da nombre al enlace para lector de pantalla', () => {
        renderWithMode('principiante', <BottomNav />);
        expect(screen.getByText('Investigar')).toBeVisible();
        expect(screen.queryByText('Investigación')).toBeNull();
        expect(screen.getByRole('link', { name: 'Investigar' })).toHaveAttribute('href', '/research');
    });

    it('Simple: iconos de 24 px y etiqueta semibold; Experto: 20 px', () => {
        const simple = renderWithMode('principiante', <BottomNav />);
        const simpleLink = screen.getByRole('link', { name: 'Inicio' });
        expect(simpleLink.querySelector('svg')?.getAttribute('class')).toContain('h-6 w-6');
        expect(screen.getByText('Inicio').className).toContain('font-semibold');
        expect(simple.container.querySelector('[data-bottom-nav]')).toHaveAttribute(
            'data-experience-mode', 'principiante');
        simple.unmount();

        renderWithMode('avanzado', <BottomNav />);
        const expertLink = screen.getByRole('link', { name: 'Inicio' });
        expect(expertLink.querySelector('svg')?.getAttribute('class')).toContain('h-5 w-5');
        expect(screen.getByText('Inicio').className).toContain('font-medium');
    });
});

describe('NavItems (cajon movil) por nivel', () => {
    it('Simple: filas de 48 px; Experto: 44 px', () => {
        const simple = renderWithMode('principiante', <NavItems />);
        expect(screen.getByRole('link', { name: /Inicio/ }).className).toContain('min-h-12');
        simple.unmount();

        renderWithMode('avanzado', <NavItems />);
        expect(screen.getByRole('link', { name: /Inicio/ }).className).toContain('min-h-11');
    });
});

describe('GlossaryTerm por nivel', () => {
    it('Simple: objetivo de 44 px y nombre accesible con la definicion', () => {
        renderWithMode('principiante', <GlossaryTerm k="wacc" />);
        const button = screen.getByRole('button', { name: /WACC/ });
        expect(button.className).toContain('min-h-11');
        // La definicion viaja en el nombre accesible: no depende del tooltip.
        expect(button.getAttribute('aria-label')).toMatch(/WACC.*:/);
        expect((button.getAttribute('aria-label') ?? '').length).toBeGreaterThan(30);
    });

    it('Simple con texto visible distinto al termino: conserva el texto visible en aria-label (WCAG 2.5.3)', () => {
        renderWithMode('principiante', <GlossaryTerm k="reverse_dcf" icon={false}>DCF inverso</GlossaryTerm>);
        const button = screen.getByRole('button', { name: /DCF inverso/i });
        expect(button.getAttribute('aria-label')).toContain('DCF inverso');
        expect(button.getAttribute('aria-label')).toContain('Reverse DCF');
    });

    it('Experto: sin objetivo grande ni definicion en el nombre', () => {
        renderWithMode('avanzado', <GlossaryTerm k="wacc" />);
        const button = screen.getByRole('button', { name: /WACC/ });
        expect(button.className).not.toContain('min-h-11');
        expect(button.getAttribute('aria-label')).toBeNull();
    });
});
