import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

let currentPathname = '/inicio';

vi.mock('next/navigation', () => ({
    usePathname: () => currentPathname,
    useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
}));

import Sidebar from '@/components/layout/Sidebar';

describe('Sidebar (navegación de escritorio)', () => {
    beforeEach(() => {
        currentPathname = '/inicio';
        document.cookie = 'gerarai-sidebar-collapsed=;path=/;max-age=0';
    });

    it('acordeón: siete hubs a la vista y cada hub despliega sus hijos', () => {
        render(<Sidebar collapsed={false} />);
        const nav = screen.getByRole('navigation', { name: 'Navegación principal' });
        const hrefs = () => [...nav.querySelectorAll('a')].map((a) => a.getAttribute('href'));
        // En /inicio ningún hub con hijos está abierto: nada de 33 filas planas.
        expect(hrefs()).toEqual([
            '/inicio', '/portfolio', '/discover', '/mercados', '/research',
            '/propicks/estrategias', '/comunidad',
        ]);
        // Cada chevron despliega solo su hub (Biblioteca, hija de
        // Investigación, incluida); la demo ya no vive en el lateral.
        const expected: Record<string, string[]> = {
            Cartera: ['/portfolio/intelligence', '/risk', '/taxes', '/calendar',
                '/corporate-actions', '/portfolio/stress', '/portfolio/what-if', '/alerts'],
            Explorar: ['/screener', '/propicks', '/insider', '/watchlist',
                '/ownership', '/temas', '/cuellos'],
            Mercados: ['/macro-calendar', '/cripto'],
            Investigación: ['/research/news', '/recomendaciones', '/track-record', '/knowledge'],
            Estrategia: ['/plan', '/dca'],
            Comunidad: ['/inversores', '/inversores/cartas', '/inversores/aprender'],
        };
        for (const [hub, children] of Object.entries(expected)) {
            fireEvent.click(screen.getByRole('button', { name: `Desplegar ${hub}` }));
            for (const href of children) expect(hrefs()).toContain(href);
            expect(hrefs()).not.toContain('/paper-trading');
            expect(screen.getByRole('button', { name: `Plegar ${hub}` }))
                .toHaveAttribute('aria-expanded', 'true');
        }
    });

    it('Ayuda vive abajo a la izquierda, en el pie y fuera de la lista principal', () => {
        const { container } = render(<Sidebar collapsed={false} />);
        const help = screen.getByRole('link', { name: 'Ayuda' });
        expect(help).toHaveAttribute('href', '/help');
        const nav = screen.getByRole('navigation', { name: 'Navegación principal' });
        expect(nav.contains(help)).toBe(false);
        const footer = container.querySelector('[data-sidebar-footer]');
        expect(footer).not.toBeNull();
        expect(footer?.contains(help)).toBe(true);
        expect(footer?.className).toContain('mt-auto');
        expect(footer?.className).toContain('shrink-0');
        // Último elemento del aside: esquina inferior, no tras Comunidad.
        const aside = container.querySelector('aside');
        expect(aside?.lastElementChild).toBe(footer);
    });

    it('a ≤900px se pliega a iconos aunque la preferencia sea expandido', () => {
        const original = window.matchMedia;
        window.matchMedia = (query: string): MediaQueryList => ({
            matches: query === '(max-width: 900px)',
            media: query,
            onchange: null,
            addEventListener: () => {},
            removeEventListener: () => {},
            addListener: () => {},
            removeListener: () => {},
            dispatchEvent: () => false,
        });
        try {
            render(<Sidebar collapsed={false} />);
            expect(screen.getByRole('complementary')).toHaveAttribute('data-collapsed', 'true');
            const research = screen.getByRole('link', { name: 'Investigación' });
            expect(research.querySelector('span')).toBeNull();
            // Sin botón de despliegue visible: a ese ancho no se puede expandir.
            expect(screen.getByRole('button', { name: 'Expandir menú' }).parentElement)
                .toHaveClass('hidden');
        } finally {
            window.matchMedia = original;
        }
    });

    it('la ruta exacta se anuncia como aria-current="page" y solo una', () => {
        render(<Sidebar collapsed={false} />);
        expect(screen.getByRole('link', { name: 'Inicio' })).toHaveAttribute('aria-current', 'page');
        const currents = screen.getAllByRole('link').filter((a) => a.getAttribute('aria-current'));
        expect(currents).toHaveLength(1);
    });

    it('una subruta mantiene el hub activo pero como aria-current="true", no "page"', () => {
        currentPathname = '/research/MSFT';
        render(<Sidebar collapsed={false} />);
        expect(screen.getByRole('link', { name: 'Investigación' })).toHaveAttribute('aria-current', 'true');
        const pages = screen.getAllByRole('link').filter((a) => a.getAttribute('aria-current') === 'page');
        expect(pages).toHaveLength(0);
    });

    it('los destinos inactivos no llevan aria-current', () => {
        currentPathname = '/watchlist';
        render(<Sidebar collapsed={false} />);
        expect(screen.getByRole('link', { name: 'Watchlist' })).toHaveAttribute('aria-current', 'page');
        expect(screen.getByRole('link', { name: 'Inicio' })).not.toHaveAttribute('aria-current');
        expect(screen.getByRole('link', { name: 'Cartera' })).not.toHaveAttribute('aria-current');
    });

    it('el botón de pliegue anuncia su estado con aria-expanded', () => {
        render(<Sidebar collapsed={false} />);
        const toggle = screen.getByRole('button', { name: 'Plegar menú' });
        expect(toggle).toHaveAttribute('aria-expanded', 'true');
        fireEvent.click(toggle);
        const expandido = screen.getByRole('button', { name: 'Expandir menú' });
        expect(expandido).toHaveAttribute('aria-expanded', 'false');
    });

    it('plegar y desplegar persiste la preferencia en la cookie', () => {
        render(<Sidebar collapsed={false} />);
        fireEvent.click(screen.getByRole('button', { name: 'Plegar menú' }));
        expect(document.cookie).toContain('gerarai-sidebar-collapsed=1');
        fireEvent.click(screen.getByRole('button', { name: 'Expandir menú' }));
        expect(document.cookie).toContain('gerarai-sidebar-collapsed=0');
    });

    it('plegado: el aside lleva data-collapsed y los enlaces conservan nombre accesible vía title', () => {
        render(<Sidebar collapsed={true} />);
        expect(screen.getByRole('complementary')).toHaveAttribute('data-collapsed', 'true');
        const research = screen.getByRole('link', { name: 'Investigación' });
        expect(research).toHaveAttribute('title', 'Investigación');
        expect(research.querySelector('span')).toBeNull(); // sin texto visible, solo icono
    });

    it('desplegado: sin data-collapsed y los enlaces llevan texto visible sin title', () => {
        render(<Sidebar collapsed={false} />);
        expect(screen.getByRole('complementary')).not.toHaveAttribute('data-collapsed');
        const research = screen.getByRole('link', { name: 'Investigación' });
        expect(research).not.toHaveAttribute('title');
        expect(research.querySelector('span')).not.toBeNull();
    });

    it('Ctrl+B y Cmd+B pliegan y despliegan el lateral y persisten la cookie', () => {
        render(<Sidebar collapsed={false} />);
        fireEvent.keyDown(window, { key: 'b', ctrlKey: true });
        expect(screen.getByRole('complementary')).toHaveAttribute('data-collapsed', 'true');
        expect(document.cookie).toContain('gerarai-sidebar-collapsed=1');
        fireEvent.keyDown(window, { key: 'b', metaKey: true });
        expect(screen.getByRole('complementary')).not.toHaveAttribute('data-collapsed');
        expect(document.cookie).toContain('gerarai-sidebar-collapsed=0');
    });

    it('la tecla b sin modificador (o con Shift/Alt) no pliega el lateral', () => {
        render(<Sidebar collapsed={false} />);
        fireEvent.keyDown(window, { key: 'b' });
        fireEvent.keyDown(window, { key: 'B', ctrlKey: true, shiftKey: true });
        fireEvent.keyDown(window, { key: 'b', ctrlKey: true, altKey: true });
        expect(screen.getByRole('complementary')).not.toHaveAttribute('data-collapsed');
    });

    it('Ctrl+B escribiendo en un campo no pliega el lateral', () => {
        render(
            <>
                <Sidebar collapsed={false} />
                <input aria-label="Buscar" />
            </>,
        );
        fireEvent.keyDown(screen.getByRole('textbox', { name: 'Buscar' }), { key: 'b', ctrlKey: true });
        expect(screen.getByRole('complementary')).not.toHaveAttribute('data-collapsed');
    });
});
