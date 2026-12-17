import { Suspense, useState } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Ajustes ya no es una página infinita: cada página real (perfil, conexiones,
// dca-alertas, ia, fiscalidad) pide solo sus datos. Los estados de borde se
// prueban por página, con las mismas acciones del servidor mockeadas.
const h = vi.hoisted(() => ({
    refresh: vi.fn(),
    locale: 'es',
    dca: null as unknown,
    ibkr: null as unknown,
    llm: null as unknown,
    llmUsage: null as unknown,
    currency: null as unknown,
    declarant: null as unknown,
}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => ({ value: h.locale }) }),
    headers: async () => new Headers(),
}));
vi.mock('next/link', () => ({
    default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ refresh: h.refresh, push: vi.fn(), replace: vi.fn() }),
    usePathname: () => '/settings/ia',
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock('@/lib/research/client', () => ({ researchRequest: vi.fn(), jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })) }));
vi.mock('@/lib/auth/sign-in-redirect', () => ({ redirectToSignIn: vi.fn(() => null) }));
vi.mock('@/lib/better-auth/auth', () => ({
    getAuth: vi.fn(async () => ({ api: { getSession: vi.fn(async () => ({ user: { id: 'u1', username: 'nico_ok' } })) } })),
}));
vi.mock('@/lib/actions/dca-settings.actions', () => ({ getDcaAlertSettings: vi.fn(async () => h.dca) }));
vi.mock('@/lib/actions/data-providers.actions', () => ({ getDataProviders: vi.fn(async () => null) }));
vi.mock('@/lib/actions/ibkr-settings.actions', () => ({ getIBKRConnection: vi.fn(async () => h.ibkr) }));
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    getLlmSettings: vi.fn(async () => h.llm),
    getLlmUsage: vi.fn(async () => h.llmUsage),
}));
vi.mock('@/lib/actions/portfolio-settings.actions', () => ({ getPortfolioCurrencySettings: vi.fn(async () => h.currency) }));
vi.mock('@/lib/actions/taxes.actions', () => ({ getTaxDeclarant: vi.fn(async () => h.declarant) }));
// jsdom no resuelve RSC asíncronos anidados. Usamos la rama real de
// fuentes sin datos. El desglose se cubre en data-sources-health.test.tsx.
vi.mock('@/components/settings/DataSourcesHealthPanel', () => import('@/components/settings/SectionRetry'));
// El panel de Telegram sondea su estado al montar; aquí no se prueba.
vi.mock('@/lib/actions/telegram.actions', () => ({
    getTelegramStatus: vi.fn(async () => null),
    startTelegramLink: vi.fn(),
    getTelegramLinkStatus: vi.fn(),
    confirmTelegramLink: vi.fn(),
}));
vi.mock('@/lib/settings/telegram-panel-fetch', () => ({
    fetchTelegramPanel: vi.fn(async () => { throw new Error('sin red'); }),
}));

import SettingsAiPage from '@/app/(root)/settings/ia/page';
import SettingsConnectionsPage from '@/app/(root)/settings/conexiones/page';
import SettingsHubPage from '@/app/(root)/settings/page';
import SettingsProfilePage from '@/app/(root)/settings/perfil/page';
import { providerLabel, statusMessage } from '@/components/settings/LlmSettingsForm';
import { createTranslator } from '@/lib/i18n/translate';
import { LocaleProvider } from '@/lib/i18n/client';

const FRESH = {"/api/settings/dca": {"up_min_level": 3, "down_max_level": 1, "configured": false, "legacy_override_count": 0, "legacy_min_level": 2, "alerts_enabled": true, "trims_enabled": false}, "/api/settings/ibkr": {"last_sync": null, "connected": false, "account_id": null, "query_id": null, "status": "not_connected", "message": "Conecta una cuenta IBKR mediante Flex, solo lectura.", "last_attempt_at": null, "last_success_at": null, "statement_date": null, "complete_query": false}, "/api/settings/llm": {"source": "platform", "status": "disabled", "provider": "opencode-go", "base_url": null, "model": null, "fallback_model": null, "reasoning_effort": "high", "enabled": false, "configured": false, "api_key_configured": false, "api_key_last4": null, "key_version": null, "billing_scope": "platform", "encryption_available": false, "message": "El proveedor de GerarAI no esta configurado.", "error": null, "providers": [{"id": "opencode-go", "label": "OpenCode Go", "base_url": "https://opencode.ai/zen/go/v1", "default_model": "deepseek-v4.1-flash", "requires_custom_url": false}, {"id": "openrouter", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "default_model": "google/gemma-4-31b-it:free", "requires_custom_url": false}, {"id": "gemini", "label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "default_model": "gemini-3.5-flash-lite", "requires_custom_url": false}, {"id": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "default_model": "gpt-4.1-mini", "requires_custom_url": false}, {"id": "groq", "label": "Groq", "base_url": "https://api.groq.com/openai/v1", "default_model": "openai/gpt-oss-120b", "requires_custom_url": false}, {"id": "custom", "label": "Otro compatible con OpenAI", "base_url": "", "default_model": "", "requires_custom_url": true}]}, "/api/settings/llm/usage": {"source": "platform", "generated_at": "2026-11-02T00:49:30.517085Z", "legs": [{"id": "opencode-go", "label": "OpenCode Go", "provider": "opencode-go-subscription", "model": "deepseek-v4.1-flash", "active": false, "state": "off", "estimated": false, "limited_until": null, "quota": null, "today": {"date": "2026-11-02", "calls": 0, "tokens": 0}, "published_limits": null}, {"id": "opencode-free", "label": "OpenCode free", "provider": "opencode-free", "model": "deepseek-v4.1-flash-free", "active": false, "state": "off", "estimated": true, "limited_until": null, "quota": null, "today": {"date": "2026-11-02", "calls": 0, "tokens": 0}, "published_limits": null}, {"id": "gemini", "label": "Gemini (AI Studio)", "provider": "gemini", "model": "gemini-3.5-flash-lite", "active": false, "state": "off", "estimated": true, "limited_until": null, "quota": null, "today": {"date": "2026-11-02", "calls": 0, "tokens": 0}, "published_limits": {"gemini-3.5-flash-lite": {"rpm": 15, "rpd": 500, "tpm": 250000}, "gemini-3.8-flash": {"rpm": 5, "rpd": 20}}}], "message": null}, "/api/portfolio/configuration": {"id": null, "name": "Main", "base_currency": "EUR", "is_default": true, "tax_currency": "EUR", "fx_source": {"source": null, "latest_rate_date": null, "base_currency": "EUR"}}, "/api/taxes/declarant": {"nif": "", "apellidos_nombre": "", "numero_declaracion": "", "telefono": "", "filed_720_before": null, "custody": {}, "custody_entities": {}, "first_acquisition_dates": {}, "partidas": []}};

const textOf = (view: { container: HTMLElement }) => (view.container.textContent ?? '').replace(/\s+/g, ' ');

function fresh(locale: 'es' | 'en') {
    h.locale = locale;
    h.dca = FRESH['/api/settings/dca'];
    h.ibkr = FRESH['/api/settings/ibkr'];
    h.llm = FRESH['/api/settings/llm'];
    h.llmUsage = FRESH['/api/settings/llm/usage'];
    h.currency = FRESH['/api/portfolio/configuration'];
    h.declarant = FRESH['/api/taxes/declarant'];
}

function empty() {
    h.dca = null;
    h.ibkr = null;
    h.llm = null;
    h.llmUsage = null;
    h.currency = null;
    h.declarant = null;
}

describe('Ajustes: estados de datos por página', () => {
    beforeEach(() => {
        window.matchMedia ??= ((query: string) => ({
            matches: false, media: query, onchange: null, addListener: vi.fn(), removeListener: vi.fn(),
            addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
        })) as never;
    });

    it('sin datos del backend: cada página muestra el aviso, y la preferencia local del chat general sigue disponible', async () => {
        h.locale = 'es';
        empty();
        const view = render(<LocaleProvider locale="es">{await SettingsAiPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>);
        const text = textOf(view);
        expect(text).toContain('No disponible ahora.');
        // Preferencia local del navegador: no depende de la config del servidor.
        expect(text).toContain('Modelo del chat general');
    });

    it('el modelo del servidor llega a la página de IA y al texto del combobox', async () => {
        window.localStorage.clear();
        h.locale = 'es';
        empty();
        h.llm = { ...FRESH['/api/settings/llm'], model: 'deepseek-v4.1-flash' };
        render(<LocaleProvider locale="es">{await SettingsAiPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>);
        expect(screen.getByRole('combobox', { name: 'Modelo del chat general' }))
            .toHaveDisplayValue('Modelo del servidor: deepseek-v4.1-flash');
    });

    it('con LLM de tenant la página de IA describe la configuración con clave propia', async () => {
        h.locale = 'es';
        empty();
        h.llm = { ...FRESH['/api/settings/llm'], source: 'tenant' };
        const view = render(<LocaleProvider locale="es">{await SettingsAiPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>);
        expect(textOf(view)).toContain('Configuración con tu clave API.');
    });

    it.each([
        ['es', 'Reintentar', 'Reintentando…', 'ibkr'],
        ['en', 'Retry', 'Retrying…', 'fuentes'],
    ] as const)('Conexiones (%s): un solo refresco para las tres secciones', async (locale, idle, waiting, firstId) => {
        h.locale = locale;
        empty();
        const content = await SettingsConnectionsPage();
        let release!: () => void;
        let ready = false;
        const data = new Promise<void>(resolve => { release = () => { ready = true; resolve(); }; });
        function Reading({ active }: { active: boolean }) {
            if (active && !ready) throw data;
            return active ? <p>Lectura terminada</p> : null;
        }
        function RouteFixture() {
            const [active, setActive] = useState(false);
            h.refresh.mockImplementation(() => setActive(true));
            return <LocaleProvider locale={locale}><Suspense fallback={null}>{content}<Reading active={active} /></Suspense></LocaleProvider>;
        }
        h.refresh.mockReset();
        const { container } = render(<RouteFixture />);
        const retry = (id: string) => within(container.querySelector<HTMLElement>(`#${id}`)!).getByRole('button', { name: idle });
        const first = retry(firstId);
        const others = [retry(firstId === 'ibkr' ? 'fuentes' : 'ibkr'), retry('salud-fuentes')];
        first.focus();
        fireEvent.click(first);
        expect(first).toHaveFocus();
        expect(first).toHaveTextContent(waiting);
        expect(first.querySelector('[aria-live="polite"]')).toHaveTextContent(waiting);
        for (const button of [first, ...others]) fireEvent.click(button);
        expect(h.refresh).toHaveBeenCalledTimes(1);
        for (const button of [first, ...others]) expect(button).toHaveAttribute('aria-disabled', 'true');
        for (const button of others) expect(button).toHaveAccessibleName(idle);
        await act(async () => { release(); await data; });
        expect(await screen.findByText('Lectura terminada')).toBeVisible();
        expect(first).toHaveFocus();
        for (const button of [first, ...others]) {
            expect(button).not.toHaveAttribute('aria-disabled', 'true');
            expect(button).toHaveAccessibleName(idle);
        }
        fireEvent.click(others[0]);
        fireEvent.click(others[0]);
        expect(h.refresh).toHaveBeenCalledTimes(3);
        h.refresh.mockReset();
    });

    it('cada acceso conserva su destino aunque IBKR y las fuentes no respondan', async () => {
        h.locale = 'es';
        empty();
        const view = render(<LocaleProvider locale="es">{await SettingsConnectionsPage()}</LocaleProvider>);
        const links = view.getByRole('navigation', { name: 'Conexiones' }).querySelectorAll('a');
        expect([...links].map(link => link.hash)).toEqual(['#ibkr', '#telegram', '#fuentes']);
        for (const link of links) expect(view.container.querySelector(link.hash)).toHaveAttribute('tabindex', '-1');
        for (const id of ['ibkr', 'fuentes']) {
            expect(view.container.querySelector(`#${id} button`)).toHaveTextContent('Reintentar');
        }
    });

    it('IBKR sin sincronizar desde hace días avisa en Conexiones y en el índice', async () => {
        h.locale = 'es';
        empty();
        const elevenDaysAgo = new Date(Date.now() - 11 * 86_400_000).toISOString();
        h.ibkr = { ...FRESH['/api/settings/ibkr'], connected: true, account_id: 'U1234567', last_success_at: elevenDaysAgo, statement_date: '2025-11-30' };
        const view = render(<LocaleProvider locale="es">{await SettingsConnectionsPage()}</LocaleProvider>);
        expect(view.container.querySelector('#ibkr [role="alert"]')).toHaveTextContent('lleva 11 días sin sincronizar');
        const hub = render(<LocaleProvider locale="es">{await SettingsHubPage()}</LocaleProvider>);
        expect(textOf(hub)).toContain('lleva 11 días sin sincronizar');
    });

    it('el índice enlaza a las cinco páginas y muestra el estado de IBKR y de los avisos DCA', async () => {
        fresh('es');
        const view = render(<LocaleProvider locale="es">{await SettingsHubPage()}</LocaleProvider>);
        const text = textOf(view);
        for (const href of ['/settings/perfil', '/settings/conexiones', '/settings/dca-alertas', '/settings/ia', '/settings/fiscalidad']) {
            expect(view.container.querySelector(`a[href="${href}"]`)).not.toBeNull();
        }
        expect(text).toContain('IBKR sin conectar.');
        expect(text).toContain('Valores activos: subida desde 3X; bajada hasta 1X.');
        expect(text).not.toMatch(/NaN|undefined|Infinity|\[object/);
    });
});

describe('Ajustes de una cuenta nueva (datos reales del backend)', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        window.matchMedia ??= ((query: string) => ({
            matches: false, media: query, onchange: null, addListener: vi.fn(), removeListener: vi.fn(),
            addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
        })) as never;
    });

    it('en castellano: cada página con sus datos, sin valores rotos', async () => {
        fresh('es');
        const ia = textOf(render(<LocaleProvider locale="es">{await SettingsAiPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>));
        expect(ia).not.toMatch(/NaN|undefined|Infinity|\[object/);
        expect(ia).toContain('El proveedor de GerarAI no está configurado.');
        expect(ia).toContain('Otro compatible con OpenAI');
        const perfil = textOf(render(<LocaleProvider locale="es">{await SettingsProfilePage()}</LocaleProvider>));
        expect(perfil).toContain('EUR · Euro');
        const conexiones = textOf(render(<LocaleProvider locale="es">{await SettingsConnectionsPage()}</LocaleProvider>));
        expect(conexiones).toContain('Vincula tu cuenta de IBKR');
    });

    it('en inglés: el estado de la IA y el proveedor «otro» ya no salen en castellano', async () => {
        fresh('en');
        const ia = textOf(render(<LocaleProvider locale="en">{await SettingsAiPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>));
        expect(ia).not.toMatch(/NaN|undefined|Infinity|\[object/);
        expect(ia).toContain("GerarAI's provider isn't set up.");
        expect(ia).toContain('Other OpenAI-compatible');
        expect(ia).not.toMatch(/no esta configurado|Otro compatible/);
        const conexiones = textOf(render(<LocaleProvider locale="en">{await SettingsConnectionsPage()}</LocaleProvider>));
        expect(conexiones).toContain('Link your IBKR account');
        expect(conexiones).not.toMatch(/Vincula tu cuenta/);
    });

    it('cada estado de la IA propia tiene su frase en inglés; uno desconocido usa la del servidor', () => {
        const en = createTranslator('en');
        const llm = FRESH['/api/settings/llm'];
        const msg = (source: string, status: string, message = 'servidor') => statusMessage({ ...llm, source, status, message } as never, en);
        expect(msg('platform', 'platform')).toBe("You're using GerarAI's provider.");
        expect(msg('tenant', 'tenant')).toBe('Set up with your key. Usage is billed by your provider.');
        expect(msg('tenant', 'missing_key')).toBe('The provider key is missing: AI is turned off.');
        expect(msg('tenant', 'disabled')).toBe('Your own AI is turned off or its settings are not valid.');
        expect(msg('tenant', 'raro')).toBe('servidor');
        expect(providerLabel({ id: 'openai', label: 'OpenAI' }, en)).toBe('OpenAI');
    });
});
