/**
 * Catálogo buscable de APIs de IA para el Cerebro (selector separado del de
 * fuentes de datos). Solo metadatos de descubrimiento: la verdad de
 * proveedores/modelos vive en el backend (tenant_config.PROVIDER_CATALOG).
 */

export const LLM_PROVIDER_CATEGORIES = [
    'razonamiento',
    'rapido',
    'barato',
    'multimodelo',
    'compatible-openai',
] as const;

const META: Record<string, { categories: readonly string[]; keywords: string }> = {
    'opencode-go': { categories: ['barato', 'compatible-openai'], keywords: 'opencode go deepseek barato suscripcion' },
    openrouter: { categories: ['multimodelo', 'compatible-openai'], keywords: 'openrouter muchos modelos claude gpt gemini deepseek' },
    gemini: { categories: ['razonamiento', 'rapido', 'barato'], keywords: 'gemini google flash pro' },
    openai: { categories: ['razonamiento', 'multimodelo'], keywords: 'openai gpt chatgpt' },
    anthropic: { categories: ['razonamiento'], keywords: 'anthropic claude sonnet opus' },
    groq: { categories: ['rapido', 'barato', 'compatible-openai'], keywords: 'groq llama rapido inferencia' },
    custom: { categories: ['compatible-openai'], keywords: 'custom otro compatible openai local ollama vllm' },
};

export function filterLlmProviders<T extends { id: string; label: string }>(
    providers: readonly T[],
    query: string,
    category: string | null,
    keepId?: string,
): T[] {
    const q = query.trim().toLowerCase();
    return providers.filter((provider) => {
        if (provider.id === keepId) return true;
        const meta = META[provider.id];
        if (category && !(meta?.categories ?? []).includes(category)) return false;
        if (!q) return true;
        const haystack = [provider.label, provider.id, meta?.keywords ?? '', ...(meta?.categories ?? [])]
            .join(' ')
            .toLowerCase();
        return q.split(/\s+/).every((word) => haystack.includes(word));
    });
}
