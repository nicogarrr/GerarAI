import { createHash } from 'node:crypto';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    getLlmSettings: vi.fn(),
    saveLlmSettings: vi.fn(),
}));
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    getLlmSettings: mocks.getLlmSettings,
    saveLlmSettings: mocks.saveLlmSettings,
}));
import { finishOpenRouterOAuth, startOpenRouterOAuth } from '@/lib/settings/openrouter-oauth';

const SECRET = 'secreto-de-prueba-con-longitud-suficiente';

beforeEach(() => {
    mocks.getLlmSettings.mockReset();
    mocks.saveLlmSettings.mockReset();
    mocks.getLlmSettings.mockResolvedValue({
        source: 'platform', provider: 'opencode-go', model: 'deepseek-v4.1-flash',
        fallback_model: null, reasoning_effort: null, encryption_available: true,
        providers: [{ id: 'openrouter', label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1', default_model: 'google/gemma-4-31b-it:free', requires_custom_url: false }],
    });
    mocks.saveLlmSettings.mockResolvedValue({});
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('OpenRouter OAuth PKCE', () => {
    it('la URL lleva challenge S256, state y key_label; el verifier no viaja en claro', () => {
        const { url, cookieValue } = startOpenRouterOAuth('user-1', SECRET);
        const parsed = new URL(url);
        expect(parsed.origin + parsed.pathname).toBe('https://openrouter.ai/auth');
        expect(parsed.searchParams.get('code_challenge_method')).toBe('S256');
        expect(parsed.searchParams.get('key_label')).toBe('GerarAI');
        expect(parsed.searchParams.get('callback_url'))
            .toMatch(/\/api\/settings\/llm\/openrouter\/callback$/);
        const state = parsed.searchParams.get('state');
        expect(state).toBeTruthy();
        expect(cookieValue).not.toContain(state!);
        expect(url).not.toContain('code_verifier');
    });

    it('state incorrecto u otro usuario: no intercambia ni guarda', async () => {
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);
        const { url, cookieValue } = startOpenRouterOAuth('user-1', SECRET);
        const state = new URL(url).searchParams.get('state');
        await expect(finishOpenRouterOAuth({
            userId: 'user-1', secret: SECRET, cookieValue, code: 'codigo', state: 'otro',
        })).resolves.toBe(false);
        await expect(finishOpenRouterOAuth({
            userId: 'user-2', secret: SECRET, cookieValue, code: 'codigo', state,
        })).resolves.toBe(false);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(mocks.saveLlmSettings).not.toHaveBeenCalled();
    });

    it('intercambia el código con el verifier sellado y guarda la clave cifrada vía BYOK', async () => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({ key: 'sk-or-v1-clave-de-prueba' }),
        });
        vi.stubGlobal('fetch', fetchMock);
        const { url, cookieValue } = startOpenRouterOAuth('user-1', SECRET);
        const params = new URL(url).searchParams;
        await expect(finishOpenRouterOAuth({
            userId: 'user-1', secret: SECRET, cookieValue,
            code: 'codigo', state: params.get('state'),
        })).resolves.toBe(true);

        expect(fetchMock).toHaveBeenCalledTimes(1);
        const [endpoint, init] = fetchMock.mock.calls[0] as [string, RequestInit];
        expect(endpoint).toBe('https://openrouter.ai/api/v1/auth/keys');
        const body = JSON.parse(String(init.body)) as Record<string, string>;
        expect(body.code).toBe('codigo');
        expect(body.code_challenge_method).toBe('S256');
        // El verifier enviado es el que genera el challenge de la URL.
        expect(createHash('sha256').update(body.code_verifier).digest('base64url'))
            .toBe(params.get('code_challenge'));
        expect(mocks.saveLlmSettings).toHaveBeenCalledWith({
            provider: 'openrouter',
            model: 'google/gemma-4-31b-it:free',
            base_url: null,
            fallback_model: null,
            reasoning_effort: null,
            enabled: true,
            api_key: 'sk-or-v1-clave-de-prueba',
        });
    });

    it('sin cifrado disponible no crea la clave en OpenRouter', async () => {
        mocks.getLlmSettings.mockResolvedValue({ encryption_available: false, providers: [] });
        const fetchMock = vi.fn();
        vi.stubGlobal('fetch', fetchMock);
        const { url, cookieValue } = startOpenRouterOAuth('user-1', SECRET);
        await expect(finishOpenRouterOAuth({
            userId: 'user-1', secret: SECRET, cookieValue,
            code: 'codigo', state: new URL(url).searchParams.get('state'),
        })).resolves.toBe(false);
        expect(fetchMock).not.toHaveBeenCalled();
    });
});
