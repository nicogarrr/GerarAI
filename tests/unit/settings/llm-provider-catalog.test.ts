import { describe, expect, it } from 'vitest';

import { filterLlmProviders } from '@/lib/settings/llm-provider-catalog';

const PROVIDERS = [
    { id: 'opencode-go', label: 'OpenCode Go' },
    { id: 'openrouter', label: 'OpenRouter' },
    { id: 'gemini', label: 'Gemini' },
    { id: 'openai', label: 'OpenAI' },
    { id: 'anthropic', label: 'Anthropic' },
    { id: 'groq', label: 'Groq' },
    { id: 'custom', label: 'Otro' },
];

describe('filterLlmProviders', () => {
    it('busca por modelo/marca y categoria, separado del catalogo de datos', () => {
        expect(filterLlmProviders(PROVIDERS, 'claude', null).map((p) => p.id)).toEqual([
            'openrouter',
            'anthropic',
        ]);
        expect(filterLlmProviders(PROVIDERS, '', 'rapido').map((p) => p.id)).toEqual([
            'gemini',
            'groq',
        ]);
    });

    it('mantiene visible el proveedor seleccionado aunque no coincida', () => {
        expect(filterLlmProviders(PROVIDERS, 'claude', null, 'groq').map((p) => p.id)).toContain('groq');
    });
});
