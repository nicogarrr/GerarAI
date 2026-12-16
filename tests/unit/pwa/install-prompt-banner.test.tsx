import { act, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import InstallPromptBanner, { isInstallBannerSuppressedPath } from '@/components/pwa/InstallPromptBanner';
import { markNotFound } from '@/lib/ui/not-found-signal';
import { requiresSession } from '@/lib/auth/session-gate';
import { KNOWN_ROUTE_PATTERNS } from '@/lib/routing/known-routes';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const pathname = vi.hoisted(() => ({ value: '/inicio' }));
vi.mock('next/navigation', () => ({ usePathname: () => pathname.value }));

const standalone = vi.fn(() => false);
vi.mock('@/lib/pwa/platform', () => ({ isStandalone: () => standalone() }));

// Banner discreto de instalación (PWA fase 1): solo sale cuando el navegador
// declara la app instalable, «Ahora no» se recuerda 14 días y con la app
// instalada nunca aparece.
function dispatchInstallPrompt(): { prompt: ReturnType<typeof vi.fn>; userChoice: Promise<{ outcome: 'accepted' }> } {
    const prompt = vi.fn(() => Promise.resolve());
    const userChoice = Promise.resolve({ outcome: 'accepted' as const });
    const event = Object.assign(new Event('beforeinstallprompt'), { prompt, userChoice });
    act(() => window.dispatchEvent(event));
    return { prompt, userChoice };
}

beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class {
        observe() {}
        disconnect() {}
    });
    window.localStorage.clear();
    standalone.mockReturnValue(false);
    pathname.value = '/inicio';
});

afterEach(() => vi.unstubAllGlobals());

describe('InstallPromptBanner', () => {
    it('no pinta nada hasta que el navegador declara la app instalable', () => {
        const { container } = render(<InstallPromptBanner />);
        expect(container).toBeEmptyDOMElement();
    });

    it('sin ResizeObserver no intercepta la oferta nativa ni pinta un aviso sin medir', () => {
        vi.stubGlobal('ResizeObserver', undefined);
        const page = render(<InstallPromptBanner />);
        const event = new Event('beforeinstallprompt', { cancelable: true });
        act(() => window.dispatchEvent(event));
        expect(event.defaultPrevented).toBe(false);
        expect(page.container).toBeEmptyDOMElement();
    });

    it('con beforeinstallprompt sale el banner con textos i18n y botones', () => {
        const { getByRole, getByText } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(getByRole('region', { name: 'ui.pwa.bannerAria' })).toBeTruthy();
        expect(getByText('ui.pwa.bannerText')).toBeTruthy();
        expect(getByRole('button', { name: 'ui.pwa.bannerInstall' })).toBeTruthy();
        expect(getByRole('button', { name: 'ui.pwa.bannerDismiss' })).toBeTruthy();
    });

    it('«Ahora no» oculta el banner y lo recuerda: no vuelve a salir en 14 días', () => {
        const first = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        fireEvent.click(first.getByRole('button', { name: 'ui.pwa.bannerDismiss' }));
        expect(first.queryByRole('region')).toBeNull();
        expect(window.localStorage.getItem('pwa-install-dismissed-at')).not.toBeNull();
        first.unmount();
        // Segunda visita (otro montaje): el evento vuelve a llegar pero no sale.
        const second = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(second.queryByRole('region')).toBeNull();
    });

    it('devuelve el foco al control anterior al descartar con teclado y no insiste en la misma sesión', () => {
        const page = render(<><button type="button">Anterior</button><InstallPromptBanner /></>);
        dispatchInstallPrompt();
        const previous = page.getByRole('button', { name: 'Anterior' });
        const dismiss = page.getByRole('button', { name: 'ui.pwa.bannerDismiss' });
        act(() => { previous.focus(); dismiss.focus(); });
        fireEvent.click(dismiss, { detail: 0 });
        expect(previous).toHaveFocus();
        expect(page.queryByRole('region')).toBeNull();
        dispatchInstallPrompt();
        expect(page.queryByRole('region')).toBeNull();
    });

    it('cerrar el diálogo nativo sin instalar cuenta como «Ahora no» (QA 2026-12-16)', async () => {
        // Desktop: el usuario cerraba el prompt nativo de Chrome y el
        // banner reaparecía en la siguiente carga, porque el descarte
        // solo se recordaba al pulsar «Ahora no».
        const first = render(<InstallPromptBanner />);
        const prompt = vi.fn(() => Promise.resolve());
        const userChoice = Promise.resolve({ outcome: 'dismissed' as const });
        const event = Object.assign(new Event('beforeinstallprompt'), { prompt, userChoice });
        act(() => window.dispatchEvent(event));
        await act(async () => {
            fireEvent.click(first.getByRole('button', { name: 'ui.pwa.bannerInstall' }));
            await userChoice;
        });
        expect(first.queryByRole('region')).toBeNull();
        expect(window.localStorage.getItem('pwa-install-dismissed-at')).not.toBeNull();
        first.unmount();
        const second = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(second.queryByRole('region')).toBeNull();
    });

    it('en la 404 no sale y la oferta ya visible se oculta de forma reactiva (QA 2026-12-16)', () => {
        // usePathname informa de la ruta desconocida, que no está en la
        // lista de suprimidas: sin la señal el aviso cubría la página de
        // error, y un atributo leído en render no era reactivo (el banner
        // visible al llegar a la 404 se quedaba pintado).
        pathname.value = '/esta-pagina-no-existe';
        act(() => markNotFound(true));
        try {
            const page = render(<InstallPromptBanner />);
            dispatchInstallPrompt();
            expect(page.container).toBeEmptyDOMElement();
        } finally {
            act(() => markNotFound(false));
        }
    });

    it('ida y vuelta válida→404→válida con oferta abierta: se oculta, vuelve y el botón sigue pulsable', async () => {
        // La señal es reactiva: el banner visible al entrar en la 404 se
        // oculta (y el efecto de medición se entera), y al volver se
        // recupera la misma oferta con su botón operativo.
        const page = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(page.getByRole('region')).toBeTruthy();
        act(() => markNotFound(true));
        expect(page.queryByRole('region')).toBeNull();
        pathname.value = '/esta-pagina-no-existe';
        page.rerender(<InstallPromptBanner />);
        expect(page.queryByRole('region')).toBeNull();
        pathname.value = '/inicio';
        act(() => markNotFound(false));
        page.rerender(<InstallPromptBanner />);
        const install = page.getByRole('button', { name: 'ui.pwa.bannerInstall' });
        const promptEvent = dispatchInstallPrompt();
        fireEvent.click(install);
        await act(async () => promptEvent.userChoice);
        expect(promptEvent.prompt).toHaveBeenCalledTimes(1);
    });

    it('pasados 14 días vuelve a ofrecerse', () => {
        window.localStorage.setItem('pwa-install-dismissed-at', String(Date.now() - 15 * 24 * 60 * 60 * 1000));
        const { getByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(getByRole('region', { name: 'ui.pwa.bannerAria' })).toBeTruthy();
    });

    it('el plazo de descarte es exactamente 14 días: a 14 d menos 1 s sigue oculto, a 14 d justos vuelve', () => {
        const DAY = 24 * 60 * 60 * 1000;
        const now = Date.now();
        vi.spyOn(Date, 'now').mockReturnValue(now);
        window.localStorage.setItem('pwa-install-dismissed-at', String(now - 14 * DAY + 1000));
        const hidden = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(hidden.queryByRole('region')).toBeNull();
        hidden.unmount();
        window.localStorage.setItem('pwa-install-dismissed-at', String(now - 14 * DAY));
        const shown = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(shown.queryByRole('region')).not.toBeNull();
        vi.restoreAllMocks();
    });

    it('beforeinstallprompt se cancela con preventDefault (el navegador no muestra su mini-infobar)', () => {
        render(<InstallPromptBanner />);
        const event = Object.assign(new Event('beforeinstallprompt', { cancelable: true }), {
            prompt: vi.fn(() => Promise.resolve()),
            userChoice: Promise.resolve({ outcome: 'accepted' as const }),
        });
        act(() => {
            window.dispatchEvent(event);
        });
        expect(event.defaultPrevented).toBe(true);
    });

    it('«Instalar» lanza el prompt nativo una sola vez y cierra el banner', async () => {
        const { getByRole, queryByRole } = render(<InstallPromptBanner />);
        const { prompt } = dispatchInstallPrompt();
        expect(prompt).not.toHaveBeenCalled();
        fireEvent.click(getByRole('button', { name: 'ui.pwa.bannerInstall' }));
        await vi.waitFor(() => expect(queryByRole('region')).toBeNull());
        expect(prompt).toHaveBeenCalledOnce();
    });

    it('con la app ya instalada (standalone) nunca sale', () => {
        standalone.mockReturnValue(true);
        const { container } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(container).toBeEmptyDOMElement();
    });

    it('appinstalled cierra el banner si estaba abierto', () => {
        const { queryByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(queryByRole('region')).not.toBeNull();
        act(() => window.dispatchEvent(new Event('appinstalled')));
        expect(queryByRole('region')).toBeNull();
    });

    it('sin localStorage disponible (modo privado) no insiste: se da por descartado', () => {
        const spy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
            throw new Error('denegado');
        });
        const { container } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(container).toBeEmptyDOMElement();
        spy.mockRestore();
    });

    it('un valor corrupto en localStorage no silencia el banner para siempre', () => {
        window.localStorage.setItem('pwa-install-dismissed-at', 'abc');
        const { queryByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(queryByRole('region')).not.toBeNull();
    });

    it('un valor «Infinity» tampoco silencia el banner (mata el mutante sin Number.isFinite)', () => {
        // Sin el isFinite, Number('Infinity') pasa el filtro y
        // now - Infinity < DISMISS_MS da siempre true: banner callado para siempre.
        window.localStorage.setItem('pwa-install-dismissed-at', 'Infinity');
        const { queryByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(queryByRole('region')).not.toBeNull();
    });

    it('si no se puede guardar el descarte, el banner se oculta igual en esta sesión', () => {
        const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
            throw new Error('lleno');
        });
        const { queryByRole, getByRole } = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        fireEvent.click(getByRole('button', { name: 'ui.pwa.bannerDismiss' }));
        expect(queryByRole('region')).toBeNull();
        spy.mockRestore();
    });

    it('sigue el contrato de acceso de todas las páginas sin meter el registro en el bundle', () => {
        for (const pattern of KNOWN_ROUTE_PATTERNS) {
            const path = pattern.replace(/\[[^\]]+\]/g, 'MSFT');
            expect(isInstallBannerSuppressedPath(path), path).toBe(!requiresSession(path));
        }
    });

    it('oculta una oferta pendiente al navegar a una ficha pública y la conserva al volver', () => {
        const view = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(view.getByRole('region')).toBeInTheDocument();
        pathname.value = '/empresa/MSFT';
        view.rerender(<InstallPromptBanner />);
        expect(view.queryByRole('region')).toBeNull();
        pathname.value = '/research/MSFT';
        view.rerender(<InstallPromptBanner />);
        expect(view.getByRole('region')).toBeInTheDocument();
    });

    it('no ofrece instalar en la portada pública de Comunidad y conserva la oferta al volver al hub privado', () => {
        pathname.value = '/comunidad-de-tesis';
        const view = render(<InstallPromptBanner />);
        const event = new Event('beforeinstallprompt', { cancelable: true });
        act(() => window.dispatchEvent(event));
        expect(event.defaultPrevented).toBe(false);
        expect(view.queryByRole('region')).toBeNull();

        pathname.value = '/comunidad';
        view.rerender(<InstallPromptBanner />);
        dispatchInstallPrompt();
        expect(view.getByRole('region')).toBeInTheDocument();

        pathname.value = '/comunidad-de-tesis';
        view.rerender(<InstallPromptBanner />);
        expect(view.queryByRole('region')).toBeNull();
        pathname.value = '/comunidad';
        view.rerender(<InstallPromptBanner />);
        expect(view.getByRole('region')).toBeInTheDocument();
    });

    it('no recupera una oferta obsoleta si se instaló durante la visita pública', () => {
        const view = render(<InstallPromptBanner />);
        dispatchInstallPrompt();
        pathname.value = '/developers';
        view.rerender(<InstallPromptBanner />);
        act(() => window.dispatchEvent(new Event('appinstalled')));
        pathname.value = '/inicio';
        view.rerender(<InstallPromptBanner />);
        expect(view.queryByRole('region')).toBeNull();
    });

    it.each([
        '/', '/sign-in', '/sign-up', '/help', '/metodologia', '/forgot-password',
        '/en', '/demo', '/developers', '/ejemplo', '/empresa/MSFT', '/t/abc', '/l/abc',
    ])(
        'en la ruta pública %s nunca sale, aunque el navegador declare la app instalable',
        (path) => {
            pathname.value = path;
            const { queryByRole } = render(<InstallPromptBanner />);
            dispatchInstallPrompt();
            expect(queryByRole('region')).toBeNull();
        },
    );
});
