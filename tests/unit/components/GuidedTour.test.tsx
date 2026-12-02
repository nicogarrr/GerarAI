import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
let currentParams = new URLSearchParams();
let currentPathname = '/inicio';

vi.mock('next/navigation', () => ({
    useRouter: () => ({ push }),
    usePathname: () => currentPathname,
    useSearchParams: () => currentParams,
}));

import GuidedTour from '@/components/GuidedTour';
import { tourDoneKey } from '@/lib/home/tour-state';

describe('GuidedTour', () => {
    beforeEach(() => {
        window.localStorage.clear();
        push.mockClear();
        currentParams = new URLSearchParams();
        currentPathname = '/inicio';
    });

    it('arranca en el paso 1 de 6 para un usuario sin marca', () => {
        render(<GuidedTour userId="u1" />);
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        expect(screen.getByText('Paso 1 de 6')).toBeInTheDocument();
    });

    it('«Siguiente» avanza de paso y navega a la pestaña siguiente', () => {
        render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
        expect(push).toHaveBeenCalledWith('/discover');
    });

    it('«Saltar tour» oculta y persiste la marca por usuario', () => {
        render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Saltar tour' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(window.localStorage.getItem(tourDoneKey('u1'))).toBe('1');
    });

    it('con la marca puesta y sin ?tour=1 no se muestra', () => {
        window.localStorage.setItem(tourDoneKey('u1'), '1');
        render(<GuidedTour userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('?tour=1 lo vuelve a mostrar aunque esté hecho (repetición desde Ayuda)', () => {
        window.localStorage.setItem(tourDoneKey('u1'), '1');
        currentParams = new URLSearchParams('tour=1');
        render(<GuidedTour userId="u1" />);
        expect(screen.getByText('Paso 1 de 6')).toBeInTheDocument();
    });

    it('la marca de otro usuario no oculta el tour del actual', () => {
        window.localStorage.setItem(tourDoneKey('otro'), '1');
        render(<GuidedTour userId="u1" />);
        expect(screen.getByRole('dialog')).toBeInTheDocument();
    });

    it('Escape equivale a «Saltar tour» y persiste', () => {
        render(<GuidedTour userId="u1" />);
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(window.localStorage.getItem(tourDoneKey('u1'))).toBe('1');
    });

    it('el paso 6 cierra con «Entendido» y persiste', () => {
        render(<GuidedTour userId="u1" />);
        for (let i = 0; i < 5; i += 1) {
            fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        }
        expect(screen.getByText('Paso 6 de 6')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Entendido' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(window.localStorage.getItem(tourDoneKey('u1'))).toBe('1');
    });

    it('los botones cumplen el objetivo táctil mínimo de 44px', () => {
        const { container } = render(<GuidedTour userId="u1" />);
        const buttons = container.querySelectorAll('button');
        expect(buttons.length).toBe(2);
        buttons.forEach((b) => expect(b.className).toContain('min-h-[44px]'));
    });
});

describe('GuidedTour (pines de fuente)', () => {
    // jsdom no observa el momento del pintado: el mecanismo anti-parpadeo se
    // fija por fuente, igual que en «Primeros pasos» (PersonalizedOverview).
    it('el arranque usa un layout effect isomórfico (sin parpadeo en primer render)', () => {
        const source = readFileSync(join(process.cwd(), 'components/GuidedTour.tsx'), 'utf8');
        expect(source).toContain("typeof window === 'undefined' ? useEffect : useLayoutEffect");
        expect(source).toContain('useIsoLayoutEffect(() =>');
    });

    it('el tooltip es solo móvil (md:hidden): la barra de pestañas que guía no existe en escritorio', () => {
        const source = readFileSync(join(process.cwd(), 'components/GuidedTour.tsx'), 'utf8');
        expect(source).toContain('md:hidden');
    });
});
