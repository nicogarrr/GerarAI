import { render, act, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const nav = vi.hoisted(() => ({ pathname: '/inicio' }));
vi.mock('next/navigation', () => ({ usePathname: () => nav.pathname }));

import Breadcrumbs from '@/components/layout/Breadcrumbs';

beforeEach(() => {
    nav.pathname = '/inicio';
    delete document.documentElement.dataset.pageBreadcrumb;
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

    it('pinta la jerarquia: enlaces con href, ultima miga como texto aria-current', () => {
        nav.pathname = '/research/BRK.B/custom-panel';
        const { container } = render(<Breadcrumbs />);
        const items = container.querySelectorAll('li');
        expect(items.length).toBe(5);
        const last = items[items.length - 1];
        const current = last.querySelector('[aria-current="page"]');
        expect(current?.textContent).toBe('custom-panel');
        const links = container.querySelectorAll('a[href]');
        expect(links.length).toBe(3);
        expect(links[links.length - 1].getAttribute('href')).toBe('/research/BRK.B');
    });

    it('el evento page-breadcrumb-name renombra la ultima miga de ESA ruta', () => {
        nav.pathname = '/research/BRK.B/custom-panel';
        const { container } = render(<Breadcrumbs />);
        act(() => {
            window.dispatchEvent(new CustomEvent('page-breadcrumb-name', {
                detail: { path: '/research/BRK.B/custom-panel', name: 'Mi panel' },
            }));
        });
        expect(container.querySelector('[aria-current="page"]')?.textContent).toBe('Mi panel');
        // El override es de un solo slot: uno de OTRA ruta lo reemplaza y la
        // miga vuelve a su etiqueta original (no se aplica el nombre ajeno).
        act(() => {
            window.dispatchEvent(new CustomEvent('page-breadcrumb-name', {
                detail: { path: '/otra', name: 'Ajedo' },
            }));
        });
        expect(container.querySelector('[aria-current="page"]')?.textContent).toBe('custom-panel');
    });

    it('el dataset guardado en hidratacion se aplica; uno malformado se ignora', async () => {
        document.documentElement.dataset.pageBreadcrumb = '{mal json';
        nav.pathname = '/research/BRK.B/custom-panel';
        const first = render(<Breadcrumbs />);
        expect(first.container.querySelector('[aria-current="page"]')?.textContent).toBe('custom-panel');
        first.unmount();
        document.documentElement.dataset.pageBreadcrumb = JSON.stringify({ path: '/research/BRK.B/custom-panel', name: 'Guardado' });
        const second = render(<Breadcrumbs />);
        await act(async () => {});
        expect(second.container.querySelector('[aria-current="page"]')?.textContent).toBe('Guardado');
    });
});
