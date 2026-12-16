import { beforeEach, describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ path: null as string | null, cookie: null as string | null }));

vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => (state.cookie ? { value: state.cookie } : undefined) }),
    headers: async () => new Headers(state.path ? { 'x-gerarai-requested-path': state.path } : {}),
}));

import { getLocale } from '@/lib/i18n/server';

describe('getLocale: rutas públicas de idioma fijo inglés', () => {
    beforeEach(() => {
        state.path = null;
        state.cookie = null;
    });
    it.each(['/en', '/demo'])('%s fuerza inglés sin cookie y con cookie en español', async (path) => {
        state.path = path;
        await expect(getLocale()).resolves.toBe('en');
        state.cookie = 'es';
        await expect(getLocale()).resolves.toBe('en');
    });
    it.each(['/en/blog', '/demo2', '/metodologia'])('%s no es ruta fija: manda la cookie o el defecto', async (path) => {
        state.path = path;
        await expect(getLocale()).resolves.toBe('es');
        state.cookie = 'en';
        await expect(getLocale()).resolves.toBe('en');
    });
    it('query strings no rompen la coincidencia exacta', async () => {
        state.path = '/en?utm=x';
        await expect(getLocale()).resolves.toBe('en');
    });
});
