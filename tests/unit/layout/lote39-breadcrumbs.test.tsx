import { render, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const nav = vi.hoisted(() => ({ pathname: '/inicio' }));
vi.mock('next/navigation', () => ({ usePathname: () => nav.pathname }));

import Breadcrumbs from '@/components/layout/Breadcrumbs';

beforeEach(() => {
    nav.pathname = '/inicio';
});
afterEach(cleanup);

describe('Breadcrumbs (lote 39)', () => {
    it('la ficha de empresa no tiene migas, pero sus subrutas si', () => {
        nav.pathname = '/research/BRK.B';
        const { container, unmount } = render(<Breadcrumbs />);
        expect(container.firstChild).toBeNull();
        unmount();
        nav.pathname = '/research/BRK.B/news';
        const { container: c2 } = render(<Breadcrumbs />);
        expect(c2.querySelector('nav')).toBeTruthy();
    });

    it('la subruta pelada de la ficha (news/sources/assistant) conserva migas', () => {
        nav.pathname = '/research/news';
        const { container } = render(<Breadcrumbs />);
        expect(container.querySelector('nav')).toBeTruthy();
    });

    it('una ruta con menos de dos migas no pinta nada', () => {
        nav.pathname = '/';
        const { container } = render(<Breadcrumbs />);
        expect(container.firstChild).toBeNull();
    });

    it('pinta solo los niveles padre: la ultima miga repite el H1 y no sale', () => {
        nav.pathname = '/research/BRK.B/custom-panel';
        const { container } = render(<Breadcrumbs />);
        const items = container.querySelectorAll('li');
        // Inicio > Research > BRK.B (custom-panel es la pagina: su nombre
        // ya es el H1, no se repite en las migas).
        expect(items.length).toBe(3);
        expect(container.querySelector('[aria-current="page"]')).toBeNull();
        expect(container.textContent).not.toContain('custom-panel');
        const links = container.querySelectorAll('a[href]');
        expect(links.length).toBe(3);
        expect(links[links.length - 1].getAttribute('href')).toBe('/research/BRK.B');
    });

    it('una pagina de primer nivel no pinta migas: solo quedaria Inicio sobre su H1', () => {
        nav.pathname = '/portfolio';
        const { container } = render(<Breadcrumbs />);
        expect(container.firstChild).toBeNull();
    });
});
