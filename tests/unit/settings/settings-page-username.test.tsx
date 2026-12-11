import { render as renderServer } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getAuth, getSession, requireAuthenticatedUser, redirectToSignIn, getPortfolioCurrencySettings } = vi.hoisted(() => ({
    getAuth: vi.fn(),
    getSession: vi.fn(),
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    redirectToSignIn: vi.fn(() => null),
    getPortfolioCurrencySettings: vi.fn(async () => null),
}));
vi.mock('@/lib/better-auth/auth', () => ({ getAuth }));
vi.mock('next/headers', () => ({
    headers: vi.fn(async () => new Headers()),
    cookies: vi.fn(async () => ({ get: () => undefined })),
}));
vi.mock('next/link', () => ({
    default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
    usePathname: () => '/settings/perfil',
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn }));
vi.mock('@/lib/actions/portfolio-settings.actions', () => ({ getPortfolioCurrencySettings }));
// El resto de formularios (LanguageForm, UsernameForm, BaseCurrencyForm) se
// prueba en SettingsEdgeStates y en sus propios tests; aquí se fija el
// cableado página de Perfil -> sesión -> prop username.
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

import SettingsProfilePage, { generateMetadata } from '@/app/(root)/settings/perfil/page';
import { LocaleProvider } from '@/lib/i18n/client';

async function show() {
    const ui = await SettingsProfilePage();
    const view = renderServer(<LocaleProvider locale="es">{ui}</LocaleProvider>);
    return view;
}

beforeEach(() => {
    vi.clearAllMocks();
    // El Panel usa useMediaQuery; jsdom no implementa matchMedia.
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
        matches: false, media: query, onchange: null,
        addEventListener: vi.fn(), removeEventListener: vi.fn(),
        addListener: vi.fn(), removeListener: vi.fn(), dispatchEvent: vi.fn(),
    })) as never;
    getAuth.mockResolvedValue({ api: { getSession } });
    getSession.mockResolvedValue({ user: { id: 'u1', username: 'nico_ok' } });
});

describe('Página de Perfil: nombre de usuario', () => {
    it('con username en sesión: llega al formulario (getSession recibe los headers resueltos)', async () => {
        const view = await show();
        expect(getSession).toHaveBeenCalledWith(expect.objectContaining({ headers: expect.any(Headers) }));
        expect(view.getByTestId('username-current')).toHaveTextContent('nico_ok');
    });

    it('cuenta antigua sin username: llega null para que elija uno', async () => {
        getSession.mockResolvedValue({ user: { id: 'u1' } });
        const view = await show();
        expect(view.getByTestId('username-missing')).toBeInTheDocument();
    });

    it('si la sesión falla, la página no se rompe: username null', async () => {
        getSession.mockRejectedValue(new Error('caído'));
        const view = await show();
        expect(view.getByTestId('username-missing')).toBeInTheDocument();
    });

    it('sin sesión válida redirige a acceso y no pide la divisa', async () => {
        requireAuthenticatedUser.mockRejectedValueOnce(new Error('no autenticado'));
        const ui = await SettingsProfilePage();
        expect(redirectToSignIn).toHaveBeenCalled();
        expect(ui).toBeNull();
        expect(getPortfolioCurrencySettings).not.toHaveBeenCalled();
    });

    it('si la fuente de divisa falla, la página sigue con el nombre de usuario', async () => {
        (getPortfolioCurrencySettings as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error('caído'));
        const view = await show();
        expect(view.getByTestId('username-current')).toHaveTextContent('nico_ok');
    });

    it('generateMetadata usa el título de Perfil', async () => {
        expect((await generateMetadata()).title).toBe('Perfil');
    });
});
