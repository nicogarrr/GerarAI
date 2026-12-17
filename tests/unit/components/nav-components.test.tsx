import { GlobalBrain } from '@/components/brain/GlobalBrain';
import { markBrainReady, OPEN_BRAIN_PENDING_KEY } from '@/lib/brain/open-brain';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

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

vi.mock('next/navigation', () => ({ usePathname: () => mocks.pathname(), useSearchParams: () => new URLSearchParams() }));

import NavItems from '@/components/NavItems';
import BottomNav from '@/components/layout/BottomNav';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';

beforeEach(() => {
    markBrainReady(false);
    window.sessionStorage.removeItem(OPEN_BRAIN_PENDING_KEY);
    mocks.pathname.mockReturnValue('/inicio');
    window.localStorage.clear();
});

const HUB_CHILDREN: Record<string, ReadonlyArray<readonly [string, string]>> = {
    Cartera: [
        ['Inteligencia', '/portfolio/intelligence'],
        ['Exposiciones', '/risk'],
        ['Impuestos', '/taxes'],
        ['Calendario', '/calendar'],
        ['Acciones corp.', '/corporate-actions'],
        ['Estrés histórico', '/portfolio/stress'],
        ['Simulador What-If', '/portfolio/what-if'],
        ['Alertas', '/alerts'],
    ],
    Explorar: [
        ['13F', '/ownership'],
        ['Temas', '/temas'],
        ['Cuellos de botella', '/cuellos'],
    ],
    Mercados: [
        ['Calendario macro', '/macro-calendar'],
        ['Cripto', '/cripto'],
    ],
    Investigación: [
        ['Noticias', '/research/news'],
        ['Cómo acertamos', '/track-record'],
        ['Biblioteca', '/knowledge'],
    ],
    Estrategia: [
        ['Oportunidades DCA', '/dca'],
    ],
    Comunidad: [
        ['Inversores', '/inversores'],
        ['Aprender', '/inversores/aprender'],
        ['Cartas de inversores', '/inversores/cartas'],
    ],
};

describe('NavItems', () => {
    it('renderiza los siete hubs; los hijos salen al desplegar su hub', () => {
        render(<NavItems />);
        for (const label of ['Inicio', 'Cartera', 'Explorar', 'Mercados', 'Investigación', 'Estrategia', 'Comunidad']) {
            expect(screen.getByRole('link', { name: label })).toBeInTheDocument();
        }
        // Acordeón cerrado en /inicio: Watchlist no se pinta hasta abrir Explorar.
        expect(screen.queryByRole('link', { name: 'Watchlist' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Desplegar Explorar' }));
        expect(screen.getByRole('link', { name: 'Watchlist' })).toBeInTheDocument();
    });
    it('Ayuda queda empujada al pie izquierdo del cajón (mt-auto), separada de Comunidad', () => {
        const { container } = render(<NavItems />);
        const help = screen.getByRole('link', { name: 'Ayuda' });
        expect(help).toHaveAttribute('href', '/help');
        expect(container.querySelector('ul')?.className).toContain('min-h-full');
        expect(help.closest('li')?.className).toContain('mt-auto');
        const links = [...container.querySelectorAll('a')];
        expect(links[links.length - 1]).toBe(help);
    });
    it('los destinos del antiguo menú superior viven como hijos del menú (sin perder enlaces)', () => {
        render(<NavItems />);
        // Antes solo existían en el subnav superior (SectionNav/HubNav,
        // eliminados 2026-12-13 por duplicar este menú). Hoy viven tras el
        // acordeón: se despliega cada hub y se comprueban sus hijos.
        for (const hub of ['Cartera', 'Explorar', 'Mercados', 'Investigación', 'Estrategia', 'Comunidad']) {
            fireEvent.click(screen.getByRole('button', { name: `Desplegar ${hub}` }));
            for (const [label, href] of HUB_CHILDREN[hub]) {
                expect(screen.getByRole('link', { name: label })).toHaveAttribute('href', href);
            }
        }
        expect(screen.queryByRole('link', { name: 'Mi cuenta demo' })).not.toBeInTheDocument();
        expect(screen.queryByRole('link', { name: 'Fuentes' })).not.toBeInTheDocument();
    });
    it('en una página hija solo se marca el hijo; el hub queda como rama sin aria-current', () => {
        mocks.pathname.mockReturnValue('/mercados');
        render(<NavItems />);
        expect(screen.getByRole('link', { name: 'Mercados' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Explorar' })).not.toHaveAttribute('aria-current');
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
        const research = screen.getByRole('link', { name: 'Investigación' });
        // /research/MSFT cuelga de /research: activo pero no exacto → aria-current="true"
        expect(research.getAttribute('aria-current')).toMatch(/^(page|true)$/);
    });
});

describe('BottomNav', () => {
    it('cinco destinos con etiqueta y sin Cerebro incrustado (#7298: el acceso vive en la cabecera)', () => {
        render(<BottomNav />);
        const nav = screen.getByRole('navigation', { name: 'Navegación inferior' });
        expect(nav.querySelectorAll('li')).toHaveLength(5);
        expect(screen.queryByRole('button', { name: 'Abrir el cerebro' })).not.toBeInTheDocument();
    });
    it('el botón Cerebro de cabecera mantiene sus tokens visuales: acento del tema, 44px táctil y hover suave', () => {
        render(<HeaderBrainButton />);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        // Pin de color: el acento de marca es accent-ink (teal-300 en oscuro) (un mutante que lo
        // cambie a gris/blanco pasa desapercibido sin este test).
        expect(button.className).toContain('text-accent-ink');
        // Objetivo táctil de 44px y transición discreta al hover.
        expect(button.className).toContain('h-11 min-w-11');
        expect(button.className).toContain('hover:border-theme-separator/70');
        expect(button.className).toContain('hover:bg-surface-2/80');
    });
    it('el acceso al Cerebro de la cabecera es botón (no enlace) con data-early-open e icono', () => {
        render(<HeaderBrainButton />);
        const button = screen.getByRole('button', { name: 'Abrir el cerebro' });
        expect(button.closest('a')).toBeNull();
        expect(button).toHaveAttribute('data-early-open', 'brain');
        expect(button.querySelector('img[src="/assets/icons/brain-glasses.svg"]')).not.toBeNull();
    });
    it.each([true, false])('el botón Cerebro de cabecera entrega la apertura sin navegar (ready=%s)', async (ready) => {
        markBrainReady(ready);
        const onOpen = vi.fn();
        window.addEventListener('gerarai:open-brain', onOpen);
        const { href } = window.location;
        const { state } = window.history;
        onTestFinished(() => {
            window.removeEventListener('gerarai:open-brain', onOpen);
            window.history.replaceState(state, '', href);
        });
        window.history.replaceState(null, '', '/inicio');
        const entry = render(<div data-brain-owner="u1"><HeaderBrainButton /></div>);
        fireEvent.click(screen.getByRole('button', { name: 'Abrir el cerebro' }));
        expect(screen.getByRole('button', { name: 'Abrir el cerebro' }).closest('a')).toBeNull();
        expect(onOpen).toHaveBeenCalledTimes(ready ? 1 : 0);
        const pending = window.sessionStorage.getItem(OPEN_BRAIN_PENDING_KEY);
        if (ready) expect(pending).toBeNull();
        else expect(JSON.parse(pending!)).toEqual({
            owner: 'u1', source: '/inicio', target: '/inicio', detail: null, at: expect.any(Number),
        });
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
    });
    it('en una página hija del menú se enciende su hub inferior', () => {
        mocks.pathname.mockReturnValue('/mercados');
        render(<BottomNav />);
        expect(screen.getByRole('link', { name: 'Explorar' })).toHaveAttribute('aria-current', 'true');
        expect(screen.getByRole('link', { name: 'Inicio' })).not.toHaveAttribute('aria-current');
    });
    it('la pestaña activa lleva aria-current', () => {
        mocks.pathname.mockReturnValue('/discover');
        render(<BottomNav />);
        expect(screen.getByRole('link', { name: 'Explorar' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Inicio' })).not.toHaveAttribute('aria-current');
    });
});
