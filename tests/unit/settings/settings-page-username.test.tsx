import { render as renderServer } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getAuth, getSession, requireAuthenticatedUser, redirectToSignIn, actions } = vi.hoisted(() => ({
    getAuth: vi.fn(),
    getSession: vi.fn(),
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    redirectToSignIn: vi.fn(() => null),
    actions: {
        getDcaAlertSettings: vi.fn(async () => null),
        getIBKRConnection: vi.fn(async () => null),
        getLlmSettings: vi.fn(async () => null),
        getLlmUsage: vi.fn(async () => null),
        getPortfolioCurrencySettings: vi.fn(async () => null),
        getTaxDeclarant: vi.fn(async () => null),
    },
}));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth }));
vi.mock('next/headers', () => ({
    headers: vi.fn(async () => new Headers()),
    cookies: vi.fn(async () => ({ get: () => undefined })),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn }));
vi.mock('@/lib/actions/dca-settings.actions', () => ({ getDcaAlertSettings: actions.getDcaAlertSettings }));
vi.mock('@/lib/actions/ibkr-settings.actions', () => ({ getIBKRConnection: actions.getIBKRConnection }));
vi.mock('@/lib/actions/llm-settings.actions', () => ({ getLlmSettings: actions.getLlmSettings, getLlmUsage: actions.getLlmUsage }));
vi.mock('@/lib/actions/portfolio-settings.actions', () => ({ getPortfolioCurrencySettings: actions.getPortfolioCurrencySettings }));
vi.mock('@/lib/actions/taxes.actions', () => ({ getTaxDeclarant: actions.getTaxDeclarant }));
// El contenido (async server component) se prueba en SettingsEdgeStates y
// UsernameForm; aquí se fija el cableado página -> sesión -> prop username.
vi.mock('@/components/settings/SettingsContent', () => ({
    default: ({ username }: { username: string | null }) => <div data-testid="settings-content" data-username={username ?? ''} />,
}));

import SettingsPage, { generateMetadata } from '@/app/(root)/settings/page';

async function show() {
    const ui = await SettingsPage();
    const view = renderServer(<>{ui}</>);
    return view;
}

beforeEach(() => {
    vi.clearAllMocks();
    getAuth.mockResolvedValue({ api: { getSession } });
    getSession.mockResolvedValue({ user: { id: 'u1', username: 'nico_ok' } });
});

describe('Página de ajustes: nombre de usuario', () => {
    it('con username en sesión: llega a SettingsContent (getSession recibe los headers resueltos)', async () => {
        const view = await show();
        expect(getSession).toHaveBeenCalledWith(expect.objectContaining({ headers: expect.any(Headers) }));
        expect(view.getByTestId('settings-content').getAttribute('data-username')).toBe('nico_ok');
    });

    it('cuenta antigua sin username: llega null para que elija uno', async () => {
        getSession.mockResolvedValue({ user: { id: 'u1' } });
        const view = await show();
        expect(view.getByTestId('settings-content').getAttribute('data-username')).toBe('');
    });

    it('si la sesión falla, la página no se rompe: username null', async () => {
        getSession.mockRejectedValue(new Error('caído'));
        const view = await show();
        expect(view.getByTestId('settings-content').getAttribute('data-username')).toBe('');
    });

    it('sin sesión válida redirige a acceso y no pide los datos de ajustes', async () => {
        requireAuthenticatedUser.mockRejectedValueOnce(new Error('no autenticado'));
        const ui = await SettingsPage();
        expect(redirectToSignIn).toHaveBeenCalled();
        expect(ui).toBeNull();
        expect(actions.getTaxDeclarant).not.toHaveBeenCalled();
    });

    it('si las fuentes de ajustes fallan, la página sigue con null en cada una', async () => {
        for (const get of Object.values(actions)) (get as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('caído'));
        const view = await show();
        expect(view.getByTestId('settings-content').getAttribute('data-username')).toBe('nico_ok');
    });

    it('generateMetadata usa el título de ajustes del locale', async () => {
        expect((await generateMetadata()).title).toBe('Ajustes');
    });
});
