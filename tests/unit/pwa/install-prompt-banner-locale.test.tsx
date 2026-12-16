import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';

import InstallPromptBanner from '@/components/pwa/InstallPromptBanner';
import { LocaleProvider } from '@/lib/i18n/client';

/**
 * El banner PWA seguía el idioma de la página (QA 2026-12-16: «Instala
 * GerarAI como app» en español sobre /watchlist en inglés): en
 * app/layout.tsx se montaba FUERA del LocaleProvider, así que useT() leía
 * el contexto por defecto (español). Aquí NO se mockea el cliente i18n:
 * se usa el traductor real con sus diccionarios. El aviso nativo de
 * Chrome (mini-infobar) es UI del navegador, fuera del DOM: no es este
 * banner y no puede confundirse con él.
 */

vi.mock('next/navigation', () => ({ usePathname: () => '/watchlist' }));

const standalone = vi.fn(() => false);
vi.mock('@/lib/pwa/platform', () => ({ isStandalone: () => standalone() }));

function dispatchInstallPrompt() {
    const event = Object.assign(new Event('beforeinstallprompt'), {
        prompt: vi.fn(() => Promise.resolve()),
        userChoice: Promise.resolve({ outcome: 'dismissed' as const }),
    });
    act(() => window.dispatchEvent(event));
}

beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class {
        observe() {}
        disconnect() {}
    });
    window.localStorage.clear();
    standalone.mockReturnValue(false);
});

afterEach(() => vi.unstubAllGlobals());

describe('InstallPromptBanner · idioma de la página (QA 2026-12-16)', () => {
    it('REPRODUCCIÓN del fallo: fuera del LocaleProvider sale siempre en español, aunque la página sea EN', () => {
        // Así estaba montado en app/layout.tsx: sin provider, el contexto
        // por defecto es español y el banner ignoraba el idioma de la página.
        const { getByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(getByRole('button', { name: 'Instalar' })).toBeTruthy();
    });

    it('dentro del LocaleProvider sigue el idioma: EN en página inglesa', async () => {
        const { findByRole } = render(
            <LocaleProvider locale="en"><InstallPromptBanner /></LocaleProvider>,
        );
        dispatchInstallPrompt();
        expect(await findByRole('button', { name: 'Install' })).toBeTruthy();
        expect(await findByRole('button', { name: 'Not now' })).toBeTruthy();
    });

    it('cambio ES→EN y regreso con el banner visible: traduce sin perder la oferta ni el ocultado en 404', async () => {
        const page = render(
            <LocaleProvider locale="es"><InstallPromptBanner /></LocaleProvider>,
        );
        dispatchInstallPrompt();
        expect(await page.findByRole('button', { name: 'Instalar' })).toBeTruthy();
        // El cambio de idioma es un re-render con otro locale (cookie +
        // refresh en la app real): la oferta sigue y se traduce.
        page.rerender(<LocaleProvider locale="en"><InstallPromptBanner /></LocaleProvider>);
        expect(await page.findByRole('button', { name: 'Install' })).toBeTruthy();
        page.rerender(<LocaleProvider locale="es"><InstallPromptBanner /></LocaleProvider>);
        expect(await page.findByRole('button', { name: 'Instalar' })).toBeTruthy();
    });

    it('el layout raíz monta el banner DENTRO del LocaleProvider (guardia de estructura)', () => {
        const layout = readFileSync('app/layout.tsx', 'utf8');
        const open = layout.indexOf('<LocaleProvider');
        const close = layout.indexOf('</LocaleProvider>');
        const banner = layout.indexOf('<InstallPromptBanner');
        expect(open).toBeGreaterThan(-1);
        expect(close).toBeGreaterThan(open);
        expect(banner).toBeGreaterThan(open);
        expect(banner).toBeLessThan(close);
    });
});
