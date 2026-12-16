import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LlmSettings, LlmUsage, LlmUsageLeg } from '@/lib/actions/llm-settings.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import SettingsAiPage from '@/app/(root)/settings/ia/page';

const api = vi.hoisted(() => ({ settings: vi.fn(), usage: vi.fn(), locale: 'es' as 'es' | 'en' }));
vi.mock('next/navigation', () => ({ usePathname: () => '/settings/ia' }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn() }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: vi.fn() }));
vi.mock('@/lib/actions/llm-settings.actions', () => ({ getLlmSettings: api.settings, getLlmUsage: api.usage }));
vi.mock('@/lib/i18n/server', async () => {
    const { translateMessage } = await import('@/lib/i18n/translate');
    return { getT: () => translateMessage.bind(null, api.locale), getFormat: () => ({}) };
});
vi.mock('@/components/ui/panel', () => ({ Panel: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));
vi.mock('@/components/settings/SettingsNav', () => ({ default: () => null }));
vi.mock('@/components/settings/SectionRetry', () => ({ default: () => <div data-testid="retry" /> }));
vi.mock('@/components/settings/LlmSettingsForm', () => ({
    default: ({ initial, storedOnly }: { initial: LlmSettings; storedOnly?: boolean }) =>
        <div data-testid="advanced" data-inactive={storedOnly}>{initial.model}</div>,
}));

const settings = { source: 'platform', provider: 'gemini', configured: true, enabled: true, status: 'platform', model: 'deepseek-stale' };
const gemini: LlmUsageLeg = {
    id: 'gemini', label: 'Gemini', provider: 'gemini', active: true, state: 'ok', estimated: true, limited_until: null,
    model: 'gemini-3.5-flash-lite → gemini-3.8-flash',
};
const go = { ...gemini, id: 'opencode-go', label: 'Go', provider: 'opencode-go', model: 'deepseek-chat' };
const usage = (legs: LlmUsageLeg[]): LlmUsage => ({ source: 'platform', generated_at: '2026-12-15T21:00:00Z', legs });
async function show(openrouter?: string) {
    render(<LocaleProvider locale={api.locale}>{await SettingsAiPage({ searchParams: Promise.resolve({ openrouter }) })}</LocaleProvider>);
}

beforeEach(() => {
    api.locale = 'es';
    api.settings.mockResolvedValue(settings);
    api.usage.mockResolvedValue(usage([gemini]));
});

describe('Ajustes IA: ruta efectiva frente a configuración guardada', () => {
    it.each(['es', 'en'] as const)('Gemini único sin modelo residual Go ni enlace vacío (%s)', async (locale) => {
        api.locale = locale;
        await show();
        expect(screen.getByText(/^(Ruta del chat|Chat route): gemini-3.5-flash-lite/)).toBeVisible();
        expect(screen.queryByText(/deepseek|hy4/i)).toBeNull();
        expect(screen.queryByTestId('advanced')).toBeNull();
        expect(document.querySelector('a[href="#llm"]')).toBeNull();
    });

    it.each(['es', 'en'] as const)('confirma OpenRouter activo cuando coincide con la ruta efectiva (%s)', async (locale) => {
        api.locale = locale;
        api.settings.mockResolvedValue({ ...settings, source: 'tenant', status: 'tenant', provider: 'openrouter' });
        api.usage.mockResolvedValue({ ...usage([]), source: 'tenant' });
        await show('ok');
        expect(screen.getByText(locale === 'es'
            ? /OpenRouter es el proveedor activo de tu cuenta/
            : /OpenRouter is your account's active provider/)).toHaveAttribute('role', 'status');
    });

    it('no confirma proveedor activo solo por el parámetro de retorno', async () => {
        api.settings.mockResolvedValue({ ...settings, source: 'tenant', status: 'tenant', provider: 'openrouter' });
        await show('ok');
        expect(screen.getByText(/No se ha podido confirmar que OpenRouter sea el proveedor activo/)).toHaveAttribute('role', 'status');
        expect(screen.queryByText(/OpenRouter es el proveedor activo de tu cuenta/)).not.toBeInTheDocument();
    });

    it('conserva una configuración propia guardada, sin tratarla como activa', async () => {
        api.settings.mockResolvedValue({ ...settings, source: 'tenant', status: 'tenant', model: 'mi-modelo' });
        await show();
        expect(screen.getByTestId('advanced')).toHaveAttribute('data-inactive', 'true');
        expect(screen.getByText(/^Ruta del chat: gemini/)).toBeVisible();
        expect(screen.queryByText(/Ruta del chat: mi-modelo/)).toBeNull();
    });

    it('selecciona Go en la cadena y no el modelo de análisis del formulario', async () => {
        api.settings.mockResolvedValue({ ...settings, provider: 'opencode-go' });
        api.usage.mockResolvedValue(usage([go, gemini]));
        await show();
        expect(screen.getByText('Ruta del chat: deepseek-chat')).toBeVisible();
        expect(screen.getByTestId('advanced')).toHaveAttribute('data-inactive', 'false');
    });

    it('si Go agota cuota, identifica solo la ruta aún disponible', async () => {
        api.settings.mockResolvedValue({ ...settings, provider: 'opencode-go' });
        api.usage.mockResolvedValue(usage([{ ...go, quota: { monthly: { percent: 100 } } }, gemini]));
        await show();
        expect(screen.getByText(/^Ruta del chat: gemini/)).toBeVisible();
        expect(screen.queryByText(/^Ruta del chat: deepseek/)).toBeNull();
    });

    it('mantiene la clave propia como origen cuando la ruta es del usuario', async () => {
        api.settings.mockResolvedValue({ ...settings, provider: 'custom', source: 'tenant', status: 'tenant', model: 'mi-modelo' });
        api.usage.mockResolvedValue({ ...usage([]), source: 'tenant' });
        await show();
        expect(screen.getByText('Ruta del chat: mi-modelo')).toBeVisible();
        expect(screen.getByText(/tu consumo lo gestiona tu proveedor/)).toBeVisible();
    });

    it('no promete una alternativa cuando se ha agotado la última cuota', async () => {
        api.usage.mockResolvedValue(usage([{ ...gemini, state: 'limited' }]));
        await show();
        expect(screen.getByText(/No se ha podido confirmar una ruta disponible/)).toBeVisible();
        expect(screen.queryByText(/usará el siguiente modelo/i)).toBeNull();
    });

    it('no anuncia una ruta desactivada aunque haya un modelo en la respuesta', async () => {
        api.usage.mockResolvedValue(usage([{ ...gemini, active: false, state: 'off' }]));
        await show();
        expect(screen.queryByText(/^Ruta del chat:/)).toBeNull();
    });

    it('si falla la lectura de uso permite reintentar sin inventar el modelo', async () => {
        api.usage.mockRejectedValue(new Error('offline'));
        await show();
        expect(screen.getByTestId('retry')).toBeVisible();
        expect(screen.queryByText(/deepseek-stale/)).toBeNull();
    });
});
