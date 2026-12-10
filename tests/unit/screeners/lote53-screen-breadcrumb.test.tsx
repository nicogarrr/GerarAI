import { act, render, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ScreenBreadcrumbName } from '@/components/screeners/ScreenBreadcrumbName';

afterEach(cleanup);

describe('ScreenBreadcrumbName (lote 53)', () => {
    it('publica el nombre en el dataset y lo emite por evento con la ruta', async () => {
        const seen: Array<{ path: string; name: string }> = [];
        const listener = (e: Event) => seen.push((e as CustomEvent).detail);
        window.addEventListener('page-breadcrumb-name', listener);
        render(<ScreenBreadcrumbName name="Crecimiento USA" />);
        expect(document.documentElement.dataset.pageBreadcrumb).toBe(
            JSON.stringify({ path: window.location.pathname, name: 'Crecimiento USA' }),
        );
        await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
        expect(seen).toEqual([{ path: window.location.pathname, name: 'Crecimiento USA' }]);
        window.removeEventListener('page-breadcrumb-name', listener);
    });

    it('al cambiar `name` sin desmontar se republican dataset y evento con el nombre nuevo (pin del auditor)', async () => {
        // Con dependencias [] la breadcrumb quedaria STALE al navegar entre
        // dos screeners sin desmontar.
        const seen: Array<{ path: string; name: string }> = [];
        const listener = (e: Event) => seen.push((e as CustomEvent).detail);
        window.addEventListener('page-breadcrumb-name', listener);
        const { rerender } = render(<ScreenBreadcrumbName name="Crecimiento USA" />);
        await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
        rerender(<ScreenBreadcrumbName name="Dividendos Europa" />);
        expect(document.documentElement.dataset.pageBreadcrumb).toBe(
            JSON.stringify({ path: window.location.pathname, name: 'Dividendos Europa' }),
        );
        await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
        expect(seen).toEqual([
            { path: window.location.pathname, name: 'Crecimiento USA' },
            { path: window.location.pathname, name: 'Dividendos Europa' },
        ]);
        window.removeEventListener('page-breadcrumb-name', listener);
    });

    it('al desmontar limpia el dataset y cancela el evento pendiente', async () => {
        const seen: unknown[] = [];
        const listener = (e: Event) => seen.push(e);
        window.addEventListener('page-breadcrumb-name', listener);
        const { unmount } = render(<ScreenBreadcrumbName name="Dividendos" />);
        unmount();
        expect(document.documentElement.dataset.pageBreadcrumb).toBeUndefined();
        await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
        expect(seen).toEqual([]);
        window.removeEventListener('page-breadcrumb-name', listener);
    });
});
