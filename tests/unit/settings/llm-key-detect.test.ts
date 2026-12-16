import { describe, expect, it } from 'vitest';

import { LLM_PROVIDER_KEY_URLS, detectLlmProviderFromKey } from '@/lib/settings/llm-key-detect';

describe('detectLlmProviderFromKey', () => {
    it.each([
        ['sk-or-v1-abc', 'openrouter'],
        ['sk-ant-api03-abc', 'anthropic'],
        ['sk-proj-abc', 'openai'],
        ['gsk_abc', 'groq'],
        ['AIzaSy-abc', 'gemini'],
        ['AQ.Ab8-abc', 'gemini'],
        ['oc_sk_abc', 'opencode-go'],
    ])('%s -> %s', (key, provider) => {
        expect(detectLlmProviderFromKey(key)).toEqual({ kind: 'provider', provider });
    });

    it('rechaza claves admin y OAuth de Anthropic', () => {
        expect(detectLlmProviderFromKey('sk-ant-admin01-abc'))
            .toEqual({ kind: 'rejected', reason: 'anthropic-admin' });
        expect(detectLlmProviderFromKey('sk-ant-oat01-abc'))
            .toEqual({ kind: 'rejected', reason: 'anthropic-oauth' });
    });

    it('sk- genérico es ambiguo y no se autoasigna', () => {
        expect(detectLlmProviderFromKey('sk-abc123')).toEqual({ kind: 'ambiguous' });
    });

    it('vacío o desconocido no detecta nada; recorta espacios al pegar', () => {
        expect(detectLlmProviderFromKey('')).toBeNull();
        expect(detectLlmProviderFromKey('otra-cosa')).toBeNull();
        expect(detectLlmProviderFromKey('  gsk_abc\n'))
            .toEqual({ kind: 'provider', provider: 'groq' });
    });

    it('enlaces oficiales de creación por proveedor, sin custom', () => {
        expect(LLM_PROVIDER_KEY_URLS).toEqual({
            'opencode-go': 'https://opencode.ai/console',
            openrouter: 'https://openrouter.ai/keys',
            gemini: 'https://aistudio.google.com/apikey',
            openai: 'https://platform.openai.com/api-keys',
            anthropic: 'https://platform.claude.com/keys/api-keys',
            groq: 'https://console.groq.com/keys',
        });
        expect(LLM_PROVIDER_KEY_URLS.custom).toBeUndefined();
    });
});
