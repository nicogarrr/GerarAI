// Persistencia de la conversación del cerebro global en sessionStorage.
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { sanitizePortfolioChatCitations } from '../chat/citations.ts';

export type StoredBrainMessage = {
    role: 'user' | 'assistant';
    content: string;
    citations?: unknown[];
    viewUsed?: boolean;
    /** Acciones propuestas clicables (solo mensajes del asistente). */
    proposedActions?: Array<{ label: string; href: string | null; panelAction: 'focus-ticker' | null }>;
    /** Confianza 0-1 de la respuesta que genera el mensaje, si el backend la calculó. */
    confidence?: number;
};

export const BRAIN_SUGGESTED_QUESTIONS = [
    '¿Cómo va mi cartera?',
    '¿Qué noticias hay de mis empresas?',
    '¿Qué tesis tengo activas?',
    '¿Qué riesgos tiene mi cartera?',
] as const;

const STORAGE_PREFIX = 'gerarai:brain:';
const MAX_MESSAGES = 30;
const MAX_CONTENT = 4000;

export function brainStorageKey(userId: string): string {
    return `${STORAGE_PREFIX}${userId}`;
}

/** Recorta a lo guardable: últimos MAX_MESSAGES, contenido acotado por mensaje. */
export function trimConversation(messages: StoredBrainMessage[]): StoredBrainMessage[] {
    return messages.slice(-MAX_MESSAGES).map(({ citations, ...message }) => {
        const safe = message.role === 'assistant' ? sanitizePortfolioChatCitations(citations) : [];
        return { ...message, content: message.content.slice(0, MAX_CONTENT), ...(safe.length ? { citations: safe } : {}) };
    });
}

export function serializeConversation(messages: StoredBrainMessage[]): string {
    return JSON.stringify(trimConversation(messages));
}

/**
 * Lo guardado vuelve a mensajes válidos o a null. Un JSON roto o una forma
 * inesperada nunca revienta el panel: se descarta y vuelve el saludo.
 */
export function restoreConversation(raw: string | null): StoredBrainMessage[] | null {
    if (!raw) return null;
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch {
        return null;
    }
    if (!Array.isArray(parsed)) return null;
    const messages: StoredBrainMessage[] = [];
    for (const item of parsed.slice(-MAX_MESSAGES)) {
        if (typeof item !== 'object' || item === null) continue;
        const candidate = item as Record<string, unknown>;
        const role = candidate.role;
        const content = candidate.content;
        if ((role !== 'user' && role !== 'assistant') || typeof content !== 'string' || !content.trim()) {
            continue;
        }
        const message: StoredBrainMessage = { role, content: content.slice(0, MAX_CONTENT) };
        const citations = role === 'assistant' ? sanitizePortfolioChatCitations(candidate.citations) : [];
        if (citations.length) message.citations = citations;
        if (role === 'assistant' && typeof candidate.viewUsed === 'boolean') message.viewUsed = candidate.viewUsed;
        // Acciones y confianza restauradas solo si tienen la forma esperada:
        // lo guardado por una versión vieja o manipulado se descarta, nunca
        // revienta el panel ni crea un enlace a donde no toca.
        if (Array.isArray(candidate.proposedActions)) {
            const actions: NonNullable<StoredBrainMessage['proposedActions']> = [];
            for (const raw of candidate.proposedActions) {
                if (typeof raw !== 'object' || raw === null) continue;
                const item = raw as Record<string, unknown>;
                if (typeof item.label !== 'string' || !item.label) continue;
                if (item.href !== null && item.href !== undefined) {
                    // Solo rutas internas: nada de `//`, esquemas ni espacios.
                    if (typeof item.href !== 'string' || !item.href.startsWith('/') || item.href.startsWith('//') || /\s/.test(item.href)) continue;
                }
                if (item.panelAction !== null && item.panelAction !== undefined && item.panelAction !== 'focus-ticker') continue;
                actions.push({
                    label: item.label,
                    href: (item.href as string | null) ?? null,
                    panelAction: (item.panelAction as 'focus-ticker' | null) ?? null,
                });
            }
            if (actions.length) message.proposedActions = actions;
        }
        if (typeof candidate.confidence === 'number' && candidate.confidence > 0 && candidate.confidence <= 1) {
            message.confidence = candidate.confidence;
        }
        messages.push(message);
    }
    return messages.length ? messages : null;
}
