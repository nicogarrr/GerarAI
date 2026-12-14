import { cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SettingsLegacyHashRedirect from '@/components/settings/SettingsLegacyHashRedirect';

const replace = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace }) }));

describe('SettingsLegacyHashRedirect', () => {
    afterEach(() => { cleanup(); replace.mockClear(); window.history.replaceState(null, '', '/settings'); });

    it('#dca (y el resto de hashes antiguos) reencaminan a su página nueva', async () => {
        const casos: Array<[string, string]> = [
            ['dca', '/settings/dca-alertas'], ['ibkr', '/settings/conexiones#ibkr'], ['telegram', '/settings/conexiones#telegram'],
            ['llm', '/settings/ia'], ['fiscal', '/settings/fiscalidad'], ['idioma', '/settings/perfil'],
            ['usuario', '/settings/perfil'], ['divisa', '/settings/perfil'],
        ];
        for (const [hash, destino] of casos) {
            replace.mockClear();
            window.history.replaceState(null, '', `/settings#${hash}`);
            const { unmount } = render(<SettingsLegacyHashRedirect />);
            await waitFor(() => expect(replace).toHaveBeenCalledWith(destino));
            unmount();
        }
    });

    it('atiende también los cambios de ancla en el índice ya montado y se limpia al salir', () => {
        const { unmount } = render(<SettingsLegacyHashRedirect />);
        window.history.replaceState(null, '', '/settings#telegram');
        window.dispatchEvent(new HashChangeEvent('hashchange'));
        expect(replace).toHaveBeenCalledWith('/settings/conexiones#telegram');
        unmount();
        window.history.replaceState(null, '', '/settings#ibkr');
        window.dispatchEvent(new HashChangeEvent('hashchange'));
        expect(replace).toHaveBeenCalledTimes(1);
    });

    it('hash desconocido o ausente: no redirige', () => {
        window.history.replaceState(null, '', '/settings#no-existe');
        render(<SettingsLegacyHashRedirect />);
        expect(replace).not.toHaveBeenCalled();
    });
});
