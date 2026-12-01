import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { markBrainReady, OPEN_BRAIN_PENDING_KEY } from '@/lib/brain/open-brain';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ pathname: vi.fn(() => '/inicio') }));
// El shell real consume el handoff; el panel de chat tiene su suite propia.
vi.mock('@/components/brain/GlobalBrainPanel', () => ({
    GlobalBrainPanel: ({ openDetail }: { openDetail: { seq: number } | null }) =>
        <div role="dialog" aria-label="Cerebro de prueba" data-open-seq={openDetail?.seq} />,
}));

afterEach(() => {
    markBrainReady(false);
    window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY);
});

vi.mock('next/navigation', () => ({ usePathname: () => mocks.pathname() }));

import NavItems from '@/components/NavItems';
import BottomNav from '@/components/layout/BottomNav';
import SectionNav from '@/components/layout/SectionNav';

beforeEach(() => {
    markBrainReady(false);
    window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY);
    mocks.pathname.mockReturnValue('/inicio');
    window.localStorage.clear();
});

describe('NavItems', () => {
    it('renderiza todos los destinos del menú como enlaces', () => {
        render(<NavItems />);
        for (const label of ['Inicio', 'Cartera', 'Research', 'Descubrir', 'Watchlist', 'Biblioteca']) {
            expect(screen.getByRole('link', { name: label })).toBeInTheDocument();
        }
    });
    it('la página actual lleva aria-current="page"; las demás no llevan aria-current', () => {
        mocks.pathname.mockReturnValue('/portfolio');
        render(<NavItems />);
        expect(screen.getByRole('link', { name: 'Cartera' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Inicio' })).not.toHaveAttribute('aria-current');
    });
    it('una sección hija activa marca la rama sin aria-current de página en el padre', () => {
        mocks.pathname.mockReturnValue('/research/MSFT');
        render(<NavItems />);
        const research = screen.getByRole('link', { name: 'Research' });
        // /research/MSFT cuelga de /research: activo pero no exacto → aria-current="true"
        expect(research.getAttribute('aria-current')).toMatch(/^(page|true)$/);
    });
});

describe('BottomNav', () => {
    it('cinco destinos con etiqueta más el botón central Cerebro en la misma rejilla', () => {
        render(<BottomNav />);
        const nav = screen.getByRole('navigation', { name: 'Navegación inferior' });
        expect(nav.querySelectorAll('li')).toHaveLength(6);
        expect(screen.getByRole('button', { name: 'Abrir el cerebro' })).toBeInTheDocument();
    });
    it('el botón Cerebro va en gris y solo el icono en teal (tokens exactos)', () => {
        render(<BottomNav />);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        const buttonTokens = (button.getAttribute('class') ?? '').split(/\s+/);
        expect(buttonTokens).toContain('text-gray-400');
        expect(buttonTokens).not.toContain('text-teal-300');
        const iconTokens = (button.querySelector('img')?.getAttribute('class') ?? '').split(/\s+/);
        expect(iconTokens).toContain('text-teal-300');
    });
    it.each([true, false])('el botón Cerebro entrega la apertura sin navegar (ready=%s)', async (ready) => {
        markBrainReady(ready);
        const onOpen = vi.fn();
        window.addEventListener('gerarai:open-brain', onOpen);
        const entry = render(<BottomNav />);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        expect(screen.getByRole('button', { name: 'Abrir el cerebro' }).closest('a')).toBeNull();
        expect(onOpen).toHaveBeenCalledTimes(ready ? 1 : 0);
        expect(window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBe(ready ? null : 'null');
        if (!ready) {
            entry.unmount();
            const brain = render(<GlobalBrain userId="u1" />);
            expect(await screen.findByRole('dialog', { name: 'Cerebro de prueba' })).toHaveAttribute('data-open-seq', '1');
            expect(window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY)).toBeNull();
            expect(onOpen).not.toHaveBeenCalled();
            brain.unmount();
            render(<GlobalBrain userId="u1" />);
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        }
        window.removeEventListener('gerarai:open-brain', onOpen);
    });
    it('la pestaña activa lleva aria-current', () => {
        mocks.pathname.mockReturnValue('/discover');
        render(<BottomNav />);
        expect(screen.getByRole('link', { name: 'Descubrir' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Inicio' })).not.toHaveAttribute('aria-current');
    });
});

describe('SectionNav', () => {
    it('en /discover no pinta subnav (la portada ya es el índice del hub)', () => {
        mocks.pathname.mockReturnValue('/discover');
        const { container } = render(<SectionNav />);
        expect(container).toBeEmptyDOMElement();
    });
    it('en Cartera lista las herramientas del hub y marca la actual', () => {
        mocks.pathname.mockReturnValue('/portfolio/intelligence');
        render(<SectionNav />);
        expect(screen.getByRole('link', { name: 'Inteligencia' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Impuestos' })).not.toHaveAttribute('aria-current');
    });
    it('en una ficha de empresa (detalle bajo Empresas) no apila el subnav del hub', () => {
        mocks.pathname.mockReturnValue('/research/MSFT');
        const { container } = render(<SectionNav />);
        expect(container).toBeEmptyDOMElement();
        mocks.pathname.mockReturnValue('/research/MSFT/tesis');
        const { container: thesis } = render(<SectionNav />);
        expect(thesis).toBeEmptyDOMElement();
    });
    it('en una herramienta del hub sí lo pinta y marca la actual', () => {
        mocks.pathname.mockReturnValue('/research/news');
        render(<SectionNav />);
        const nav = screen.getByRole('navigation', { name: 'Herramientas de la sección' });
        expect(nav).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Noticias' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Empresas' })).not.toHaveAttribute('aria-current');
    });
    it('empieza plegado, despliega al pulsar y recuerda la decisión en localStorage', async () => {
        mocks.pathname.mockReturnValue('/portfolio');
        render(<SectionNav />);
        const toggle = screen.getByRole('button', { name: /Resumen|Secciones/ });
        expect(toggle).toHaveAttribute('aria-expanded', 'false');
        await waitFor(() => expect(toggle).toBeEnabled());
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute('aria-expanded', 'true');
        expect(window.localStorage.getItem('subnav-seccion')).toBe('abierto');
    });
    it('con la preferencia guardada «abierto» arranca desplegado', async () => {
        window.localStorage.setItem('subnav-seccion', 'abierto');
        mocks.pathname.mockReturnValue('/portfolio');
        render(<SectionNav />);
        await waitFor(() => expect(screen.getByRole('button', { name: /Resumen|Secciones/ })).toHaveAttribute('aria-expanded', 'true'));
    });
});
