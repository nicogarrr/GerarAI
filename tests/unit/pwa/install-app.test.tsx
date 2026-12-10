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
    it('siempre pinta la sección con su título y aria sano', async () => {
        const { getByTestId, getByRole } = render(<InstallApp />);
        expect(getByTestId('install-app')).toBeTruthy();
        expect(getByRole('heading', { name: 'ui.pwa.title' })).toBeTruthy();
        await flushMicrotasks();
    });

    it('con la app ya instalada lo dice y no ofrece nada más', async () => {
        standalone.mockReturnValue(true);
        const { getByText, queryByRole } = render(<InstallApp />);
        await flushMicrotasks();
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        expect(queryByRole('button')).toBeNull();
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

    it('el evento de prompt solo se usa una vez: sin deferred no relanza prompt()', async () => {
        const { getByRole, getByText } = render(<InstallApp />);
        await flushMicrotasks();
        const { prompt } = dispatchInstallPrompt('accepted');
        await act(async () => {
            fireEvent.click(getByRole('button', { name: 'ui.pwa.installButton' }));
            await Promise.resolve();
        });
        // Ya instalada: no hay botón ni segundo prompt aunque llegue otro evento.
        expect(getByText('ui.pwa.installed')).toBeTruthy();
        dispatchInstallPrompt('accepted');
        expect(prompt).toHaveBeenCalledOnce();
    });
});
