import { act, fireEvent, render } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import InstallApp from '@/components/pwa/InstallApp';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

const ios = vi.fn(() => false);
const standalone = vi.fn(() => false);
vi.mock('@/lib/pwa/platform', () => ({
    isIos: () => ios(),
    isStandalone: () => standalone(),
}));

// InstallApp (/security): modo según plataforma (instalada, iOS, prompt
// nativo, instrucciones manuales) y flujo del botón de instalación, que el
// navegador solo deja disparar una vez.
async function flushMicrotasks() {
    await act(async () => {
        await Promise.resolve();
    });
}

function dispatchInstallPrompt(outcome: 'accepted' | 'dismissed' = 'accepted') {
    const prompt = vi.fn(() => Promise.resolve());
    const userChoice = Promise.resolve({ outcome });
    const event = Object.assign(new Event('beforeinstallprompt'), { prompt, userChoice });
    act(() => window.dispatchEvent(event));
    return { prompt, userChoice };
}

beforeEach(() => {
    ios.mockReturnValue(false);
    standalone.mockReturnValue(false);
});

describe('InstallApp', () => {
    it('siempre pinta la sección como región con nombre accesible', async () => {
        const { getByRole } = render(<InstallApp />);
        // Región con nombre: el aria-labelledby apunta al h2 (no un <section>
        // anónimo, que para un lector de pantalla no es landmark).
        expect(getByRole('region', { name: 'ui.pwa.title' })).toBeTruthy();
        await flushMicrotasks();
    });

    it('con la app ya instalada lo dice y no ofrece nada más', async () => {
        standalone.mockReturnValue(true);
        const { getByText, queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        expect(queryByRole('button')).toBeNull();
    });

    it('en standalone un beforeinstallprompt (no debería emitirse) se ignora del todo', async () => {
        // Candado en standalone: Chromium no emite el evento con la app
        // instalada, pero si llegara, la oferta no puede reaparecer.
        standalone.mockReturnValue(true);
        const { getByText, queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        const { prompt } = dispatchInstallPrompt('accepted');
        await flushMicrotasks();
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        expect(queryByRole('button')).toBeNull();
        expect(prompt).not.toHaveBeenCalled();
    });

    it('en iOS sin instalar explica el paso manual de Safari', async () => {
        ios.mockReturnValue(true);
        const { getByTestId, queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        expect(getByTestId('install-ios')).toBeTruthy();
        expect(queryByRole('button')).toBeNull();
    });

    it('en escritorio sin prompt nativo muestra las instrucciones manuales', async () => {
        const { getByTestId } = render(<InstallApp />);
        await flushMicrotasks();
        expect(getByTestId('install-manual')).toBeTruthy();
    });

    it('con beforeinstallprompt ofrece el botón y al aceptar queda instalada', async () => {
        const { getByRole, getByText } = render(<InstallApp />);
        await flushMicrotasks();
        const { prompt } = dispatchInstallPrompt('accepted');
        const button = getByRole('button', { name: 'ui.pwa.installButton' });
        await act(async () => {
            fireEvent.click(button);
            await Promise.resolve();
        });
        expect(prompt).toHaveBeenCalledOnce();
        expect(getByText('ui.pwa.installed')).toBeTruthy();
    });

    it('si el usuario descarta el prompt nativo vuelve a las instrucciones manuales', async () => {
        const { getByRole, getByTestId } = render(<InstallApp />);
        await flushMicrotasks();
        dispatchInstallPrompt('dismissed');
        await act(async () => {
            fireEvent.click(getByRole('button', { name: 'ui.pwa.installButton' }));
            await Promise.resolve();
        });
        expect(getByTestId('install-manual')).toBeTruthy();
    });

    it('appinstalled (instalada por fuera) cambia el estado a instalada', async () => {
        const { getByText } = render(<InstallApp />);
        await flushMicrotasks();
        act(() => window.dispatchEvent(new Event('appinstalled')));
        expect(getByText('ui.pwa.installed')).toBeTruthy();
    });

    it('con la app ya instalada un nuevo beforeinstallprompt no reabre la oferta', async () => {
        const { getByRole, getByText, queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        const first = dispatchInstallPrompt('accepted');
        await act(async () => {
            fireEvent.click(getByRole('button', { name: 'ui.pwa.installButton' }));
            await Promise.resolve();
        });
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        // Regla fijada: instalada en esta sesión => se ignora el evento, no
        // vuelve el botón y el segundo evento jamás se dispara.
        const second = dispatchInstallPrompt('accepted');
        expect(queryByRole('button')).toBeNull();
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        expect(second.prompt).not.toHaveBeenCalled();
        expect(first.prompt).toHaveBeenCalledOnce();
    });

    it('beforeinstallprompt queda cancelado (sin mini-barra del navegador)', async () => {
        render(<InstallApp />);
        await flushMicrotasks();
        const event = Object.assign(new Event('beforeinstallprompt', { cancelable: true }), {
            prompt: vi.fn(),
            userChoice: Promise.resolve({ outcome: 'dismissed' as const }),
        });
        act(() => window.dispatchEvent(event));
        expect(event.defaultPrevented).toBe(true);
    });

    it('tras descartar, un segundo evento es el que se dispara (no el viejo)', async () => {
        const { getByRole, getByTestId } = render(<InstallApp />);
        await flushMicrotasks();
        const first = dispatchInstallPrompt('dismissed');
        await act(async () => {
            fireEvent.click(getByRole('button', { name: 'ui.pwa.installButton' }));
            await Promise.resolve();
        });
        expect(getByTestId('install-manual')).toBeTruthy();
        const second = dispatchInstallPrompt('accepted');
        await act(async () => {
            fireEvent.click(getByRole('button', { name: 'ui.pwa.installButton' }));
            await Promise.resolve();
        });
        expect(first.prompt).toHaveBeenCalledOnce();
        expect(second.prompt).toHaveBeenCalledOnce();
    });

    it('appinstalled con el prompt pendiente cierra la oferta y suelta el evento', async () => {
        const { queryByRole, getByText } = render(<InstallApp />);
        await flushMicrotasks();
        const { prompt } = dispatchInstallPrompt('accepted');
        expect(getByText('ui.pwa.installButton')).toBeTruthy();
        act(() => window.dispatchEvent(new Event('appinstalled')));
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        expect(queryByRole('button')).toBeNull();
        // Y un prompt posterior tampoco reabre (instalada fuera de la app).
        dispatchInstallPrompt('accepted');
        expect(queryByRole('button')).toBeNull();
        expect(prompt).not.toHaveBeenCalled();
    });

    it('sin evento diferido el botón de instalar no existe (guard !deferred)', async () => {
        const { queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        expect(queryByRole('button', { name: 'ui.pwa.installButton' })).toBeNull();
    });

    it('al desmontar quita los listeners: eventos posteriores no rompen', async () => {
        const { unmount } = render(<InstallApp />);
        await flushMicrotasks();
        unmount();
        expect(() => {
            dispatchInstallPrompt('accepted');
            window.dispatchEvent(new Event('appinstalled'));
        }).not.toThrow();
    });

    it('sin fugas: al desmontar se quita EXACTAMENTE cada listener enganchado (misma referencia)', async () => {
        // En React 19 un setState tras desmontar ya no avisa: "no rompe" no
        // prueba nada. La prueba real de fugas es parear add/remove con la
        // misma función: si falta un remove o la referencia no coincide, hay fuga.
        const addSpy = vi.spyOn(window, 'addEventListener');
        const removeSpy = vi.spyOn(window, 'removeEventListener');
        const { unmount } = render(<InstallApp />);
        await flushMicrotasks();
        const added = addSpy.mock.calls.map(([type, handler]) => [type, handler]);
        unmount();
        const removed = removeSpy.mock.calls.map(([type, handler]) => [type, handler]);
        addSpy.mockRestore();
        removeSpy.mockRestore();
        expect(added.length).toBeGreaterThan(0);
        expect(removed).toHaveLength(added.length);
        for (const pair of added) expect(removed).toContainEqual(pair);
    });
});
