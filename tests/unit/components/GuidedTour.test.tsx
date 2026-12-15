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

const openBrain = vi.hoisted(() => vi.fn());
vi.mock('@/lib/brain/open-brain', () => ({ openBrain }));

import GuidedTour from '@/components/GuidedTour';
import { tourDoneKey } from '@/lib/home/tour-state';

describe('GuidedTour', () => {
    beforeEach(() => {
        window.localStorage.clear();
        delete document.body.dataset.guidedTour;
        push.mockClear();
        openBrain.mockClear();
        // Por defecto el tour se pide (?tour=1, como desde Ayuda): el
        // auto-arranque al entrar se quitó (auditoría 5) y cada test que
        // necesita el tour en marcha parte de la petición explícita.
        currentParams = new URLSearchParams('tour=1');
        currentPathname = '/inicio';
        window.history.replaceState(null, '', '/inicio?tour=1');
    });

    it('?tour=1 arranca en el paso 1 de 6', () => {
        render(<GuidedTour userId="u1" />);
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        expect(screen.getByText('Paso 1 de 6')).toBeInTheDocument();
    });

    it('consume solo la petición del tour sin añadir historial y no lo abre al recargar', () => {
        window.history.replaceState(null, '', '/inicio?tour=1&vista=lista#mercado');
        const entries = window.history.length;
        const page = render(<GuidedTour userId="u1" />);
        expect(screen.getByText('Paso 1 de 6')).toBeInTheDocument();
        expect(window.location.pathname + window.location.search + window.location.hash).toBe('/inicio?vista=lista#mercado');
        expect(window.history.length).toBe(entries);
        fireEvent.click(screen.getByRole('button', { name: 'Saltar tour' }));
        page.unmount();
        currentParams = new URLSearchParams(window.location.search);
        render(<GuidedTour userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('sin ?tour=1 no arranca solo aunque no haya marca (accesible desde Ayuda)', () => {
        currentParams = new URLSearchParams();
        render(<GuidedTour userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('«Siguiente» avanza de paso y navega a la pestaña siguiente', () => {
        render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
        expect(push).toHaveBeenCalledWith('/discover');
    });

    it('el paso Cerebro abre el chat del Cerebro al llegar y ningún otro paso lo hace', () => {
        render(<GuidedTour userId="u1" />);
        const next = () => fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        next();
        next();
        expect(screen.getByText('Paso 3 de 6')).toBeInTheDocument();
        expect(openBrain).not.toHaveBeenCalled();
        next();
        expect(screen.getByText('Paso 4 de 6')).toBeInTheDocument();
        expect(openBrain).toHaveBeenCalledTimes(1);
        next();
        expect(screen.getByText('Paso 5 de 6')).toBeInTheDocument();
        expect(openBrain).toHaveBeenCalledTimes(1);
    });

    it('«Saltar tour» oculta y persiste la marca por usuario', () => {
        render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Saltar tour' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(window.localStorage.getItem(tourDoneKey('u1'))).toBe('1');
    });

    it('con la marca puesta y sin ?tour=1 no se muestra', () => {
        window.localStorage.setItem(tourDoneKey('u1'), '1');
        currentParams = new URLSearchParams();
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

    it('no arranca fuera de /inicio aunque no haya marca (solo Inicio)', () => {
        currentPathname = '/portfolio';
        render(<GuidedTour userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('?tour=1 fuera de /inicio tampoco arranca', () => {
        currentPathname = '/portfolio';
        currentParams = new URLSearchParams('tour=1');
        render(<GuidedTour userId="u1" />);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('una vez en marcha, navegar a otra pestaña no lo reinicia', () => {
        const { rerender } = render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
        currentPathname = '/discover'; // el router.push ya navegó
        rerender(<GuidedTour userId="u1" />);
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
    });

    it('volver a /inicio a mitad del tour no lo reinicia', () => {
        const { rerender } = render(<GuidedTour userId="u1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
        currentPathname = '/discover';
        rerender(<GuidedTour userId="u1" />);
        currentPathname = '/inicio'; // re-ejecuta el efecto de arranque
        rerender(<GuidedTour userId="u1" />);
        expect(screen.getByText('Paso 2 de 6')).toBeInTheDocument();
    });

    it('el diálogo es NO modal (sin aria-modal: la barra guía sigue usable) y el foco entra en la acción principal', () => {
        render(<GuidedTour userId="u1" />);
        expect(screen.getByRole('dialog')).not.toHaveAttribute('aria-modal', 'true');
        expect(screen.getByRole('button', { name: 'Siguiente' })).toHaveFocus();
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(screen.getByRole('button', { name: 'Siguiente' })).toHaveFocus();
    });

    it('el tooltip se muestra también en escritorio (sin md:hidden: en vivo /inicio?tour=1 no mostraba nada a 1920 px)', () => {
        render(<GuidedTour userId="u1" />);
        expect(screen.getByRole('dialog').className).not.toContain('md:hidden');
        expect(screen.getByRole('dialog').className).toContain('env(safe-area-inset-bottom)');
    });

    it('en marcha marca <body> para que el flotante del Cerebro se aparte y va por encima de él (z-[60] > z-50)', () => {
        render(<GuidedTour userId="u1" />);
        expect(document.body.dataset.guidedTour).toBe('active');
        expect(screen.getByRole('dialog').className).toContain('z-[60]');
        fireEvent.click(screen.getByRole('button', { name: 'Saltar tour' }));
        expect(document.body.dataset.guidedTour).toBeUndefined();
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

    it('el tooltip NO es solo móvil: en escritorio /inicio?tour=1 no mostraba nada (A12, Persona 1)', () => {
        const source = readFileSync(join(process.cwd(), 'components/GuidedTour.tsx'), 'utf8');
        expect(source).not.toContain('md:hidden');
    });
});
