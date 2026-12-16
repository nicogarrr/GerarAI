/**
 * Autodetección de proveedor por prefijo de clave (BYOK) y enlaces oficiales
 * para crearla. Puro y sin red: la clave nunca sale del navegador aquí ni se
 * registra; solo se mira su prefijo.
 */

export type LlmKeyDetection =
    | { kind: 'provider'; provider: string }
    | { kind: 'rejected'; reason: 'anthropic-admin' | 'anthropic-oauth' }
    | { kind: 'ambiguous' }
    | null;

/** Página oficial de creación de clave por proveedor. Sin entrada = sin enlace. */
export const LLM_PROVIDER_KEY_URLS: Record<string, string> = {
    'opencode-go': 'https://opencode.ai/console',
    openrouter: 'https://openrouter.ai/keys',
    gemini: 'https://aistudio.google.com/apikey',
    openai: 'https://platform.openai.com/api-keys',
    anthropic: 'https://platform.claude.com/keys/api-keys',
    groq: 'https://console.groq.com/keys',
};

export function detectLlmProviderFromKey(rawKey: string): LlmKeyDetection {
    const key = rawKey.trim();
    if (!key) return null;
    // Antes que el genérico de Anthropic: una clave admin/OAuth no sirve
    // como clave de la Messages API y guardarla solo daría 401 después.
    if (key.startsWith('sk-ant-admin01-')) return { kind: 'rejected', reason: 'anthropic-admin' };
    if (key.startsWith('sk-ant-oat01-')) return { kind: 'rejected', reason: 'anthropic-oauth' };
    if (key.startsWith('sk-or-v1-')) return { kind: 'provider', provider: 'openrouter' };
    if (key.startsWith('sk-ant-')) return { kind: 'provider', provider: 'anthropic' };
    if (key.startsWith('sk-proj-')) return { kind: 'provider', provider: 'openai' };
    if (key.startsWith('gsk_')) return { kind: 'provider', provider: 'groq' };
    if (key.startsWith('AIza') || key.startsWith('AQ.')) return { kind: 'provider', provider: 'gemini' };
    if (key.startsWith('oc_sk_')) return { kind: 'provider', provider: 'opencode-go' };
    // sk- a secas lo usan varios proveedores (DeepSeek, OpenCode…): no adivinar.
    if (key.startsWith('sk-')) return { kind: 'ambiguous' };
    return null;
}
