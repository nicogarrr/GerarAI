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
        document.cookie = 'cavaai-sidebar-collapsed=;path=/;max-age=0';
    });

    it('los destinos primarios y sus hijos salen con su href, sin Biblioteca', () => {
        render(<Sidebar collapsed={false} />);
        const nav = screen.getByRole('navigation', { name: 'Navegación principal' });
        const hrefs = [...nav.querySelectorAll('a')].map((a) => a.getAttribute('href'));
        // 6 hubs (Inicio, Cartera, Explorar, Mercados, Investigación,
        // Estrategia); los 31 destinos de antes siguen todos, indentados
        // bajo su hub. Biblioteca (/knowledge) fuera por decisión de
        // Nicolás (2026-12-12); Comunidad sin hub real todavía.
        expect(hrefs).toEqual([
            '/inicio',
            '/portfolio', '/portfolio/intelligence', '/risk', '/taxes', '/calendar',
            '/corporate-actions', '/portfolio/stress', '/portfolio/what-if', '/paper-trading',
            '/alerts',
            '/discover', '/screener', '/propicks', '/insider', '/watchlist',
            '/inversores', '/ownership', '/inversores/aprender', '/temas', '/cuellos',
            '/mercados', '/macro-calendar', '/cripto',
            '/research', '/research/news', '/recomendaciones', '/track-record',
            '/propicks/estrategias', '/plan', '/dca',
        ]);
    });

    it('Ayuda vive al pie del lateral, fuera del menú principal (A14)', () => {
        render(<Sidebar collapsed={false} />);
        const help = screen.getByRole('link', { name: 'Ayuda' });
        expect(help).toHaveAttribute('href', '/help');
        const nav = screen.getByRole('navigation', { name: 'Navegación principal' });
        expect(nav.contains(help)).toBe(false);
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
        expect(document.cookie).toContain('cavaai-sidebar-collapsed=1');
        fireEvent.click(screen.getByRole('button', { name: 'Expandir menú' }));
        expect(document.cookie).toContain('cavaai-sidebar-collapsed=0');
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
});
