// Persistencia de la conversación del cerebro global en sessionStorage.
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { sanitizePortfolioChatCitations } from '../chat/citations.ts';
// @ts-expect-error Node strip-types requires the explicit TS extension.
import { redactSecretsInText } from '../upstream/redact.ts';

export type StoredBrainMessage = {
    role: 'user' | 'assistant';
    content: string;
    citations?: unknown[];
    viewUsed?: boolean;
    /** Vista consultada al responder (p. ej. «AAPL · Valoración»): foto del
        contexto de la decisión, no la página que se esté viendo al reabrir. */
    viewLabel?: string;
    /** Riesgos tipados de la respuesta: sin persistirlos, la decisión se
        releía tras recargar sin sus riesgos (confianza y acciones sí volvían). */
    risks?: Array<{ kind: string; detail: string }>;
    /** Acciones propuestas clicables (solo mensajes del asistente). */
    proposedActions?: Array<{ label: string; href: string | null; panelAction: 'focus-ticker' | null }>;
    /** Confianza 0-1 de la respuesta que genera el mensaje, si el backend la calculó. */
    confidence?: number;
    /** Traza de herramientas de esta respuesta: que se llamo y que salio. */
    toolTrace?: Array<{ tool: string; arguments: Record<string, unknown>; result: string; status: string }>;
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
const MAX_VIEW_LABEL = 120;
const MAX_RISKS = 10;
const MAX_TOOL_TRACE = 12;
const MAX_RISK_KIND = 64;
const MAX_RISK_DETAIL = 500;

/** Etiqueta de vista guardable o undefined: texto acotado, sin huecos. */
function cleanViewLabel(value: unknown): string | undefined {
    if (typeof value !== 'string') return undefined;
    const label = value.trim().slice(0, MAX_VIEW_LABEL);
    return label || undefined;
}

/** Riesgos guardables: forma tipada, acotados y sin duplicados exactos. */
function cleanRisks(value: unknown): StoredBrainMessage['risks'] {
    if (!Array.isArray(value)) return undefined;
    const risks: NonNullable<StoredBrainMessage['risks']> = [];
    const seen = new Set<string>();
    for (const raw of value) {
        if (risks.length >= MAX_RISKS) break;
        if (typeof raw !== 'object' || raw === null) continue;
        const item = raw as Record<string, unknown>;
        if (typeof item.kind !== 'string' || typeof item.detail !== 'string') continue;
        const kind = item.kind.trim().slice(0, MAX_RISK_KIND);
        const detail = item.detail.trim().slice(0, MAX_RISK_DETAIL);
        if (!kind || !detail) continue;
        const key = `${kind}\n${detail}`;
        if (seen.has(key)) continue;
        seen.add(key);
        risks.push({ kind, detail });
    }
    return risks.length ? risks : undefined;
}

type TraceScalar = string | number | boolean | null;

function traceText(value: string, limit: number): string {
    return redactSecretsInText(value.slice(0, 2048)).slice(0, limit);
}

function traceScalar(value: unknown): TraceScalar | undefined {
    if (typeof value === 'string') return traceText(value, 240);
    if (value === null || typeof value === 'boolean' || (typeof value === 'number' && Number.isFinite(value))) return value;
    return undefined;
}

/**
 * Etiqueta legible de una herramienta de la traza guardada: las
 * conversaciones antiguas pueden traer nombres internos
 * (`ruta:portfolio_theses`) que nunca deben volver a pintarse en crudo.
 */
function toolTraceLabel(tool: string): string {
    const name = tool.trim();
    if (!name || name.startsWith('ruta:')) return 'Datos guardados';
    const known: Record<string, string> = {
        fuentes_citadas: 'Fuentes citadas',
        contexto_pagina: 'Contexto de la página',
        cerebro: 'Cerebro',
        screener_lenguaje_natural: 'Buscador de empresas',
    };
    if (known[name]) return known[name];
    if (/^[a-z0-9]+(?:_[a-z0-9]+)*$/.test(name)) {
        const label = name.replace(/_/g, ' ');
        return label.charAt(0).toUpperCase() + label.slice(1);
    }
    return name.slice(0, 80);
}

/** Traza guardable: forma tipada y acotada, sin claves sensibles. */
function cleanToolTrace(value: unknown): StoredBrainMessage['toolTrace'] {
    if (!Array.isArray(value)) return undefined;
    const entries: NonNullable<StoredBrainMessage['toolTrace']> = [];
    for (const raw of value) {
        if (entries.length >= MAX_TOOL_TRACE) break;
        if (typeof raw !== 'object' || raw === null) continue;
        const item = raw as Record<string, unknown>;
        if (typeof item.tool !== 'string' || !item.tool.trim()) continue;
        const args: [string, TraceScalar | TraceScalar[]][] = [];
        if (typeof item.arguments === 'object' && item.arguments !== null) {
            for (const [key, val] of Object.entries(item.arguments as Record<string, unknown>).slice(0, 12)) {
                if (/token|secret|password|api[_-]?key|authorization|cookie|credential|__proto__/i.test(key)) continue;
                const clean = Array.isArray(val)
                    ? val.slice(0, 8).map(traceScalar).filter((entry) => entry !== undefined)
                    : traceScalar(val);
                // Los objetos anidados solo se pintaban como [object Object].
                // No persistir el contenido opaco ni metadatos que no se muestran.
                if (clean !== undefined) args.push([traceText(key, 60), clean]);
            }
        }
        entries.push({
            tool: traceText(toolTraceLabel(item.tool), 80),
            arguments: Object.fromEntries(args),
            result: typeof item.result === 'string' ? traceText(item.result, 240) : '',
            status: typeof item.status === 'string' ? traceText(item.status, 20) : 'ok',
        });
    }
    return entries.length ? entries : undefined;
}

export function brainStorageKey(userId: string): string {
    return `${STORAGE_PREFIX}${userId}`;
}

/** Recorta a lo guardable: últimos MAX_MESSAGES, contenido acotado por mensaje. */
export function trimConversation(messages: StoredBrainMessage[]): StoredBrainMessage[] {
    return messages.slice(-MAX_MESSAGES).map(({ citations, viewLabel, risks, toolTrace, ...message }) => {
        const safe = message.role === 'assistant' ? sanitizePortfolioChatCitations(citations) : [];
        const label = message.role === 'assistant' ? cleanViewLabel(viewLabel) : undefined;
        const clean = message.role === 'assistant' ? cleanRisks(risks) : undefined;
        const trace = message.role === 'assistant' ? cleanToolTrace(toolTrace) : undefined;
        return {
            ...message,
            content: message.content.slice(0, MAX_CONTENT),
            ...(safe.length ? { citations: safe } : {}),
            ...(label ? { viewLabel: label } : {}),
            ...(clean ? { risks: clean } : {}),
            ...(trace ? { toolTrace: trace } : {}),
        };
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
        // Contexto de la decisión restaurado con la misma forma acotada con
        // la que se guardó: una etiqueta o un riesgo manipulados en
        // sessionStorage se descartan, no se pintan tal cual.
        if (role === 'assistant') {
            const label = cleanViewLabel(candidate.viewLabel);
            if (label) message.viewLabel = label;
            const risks = cleanRisks(candidate.risks);
            if (risks) message.risks = risks;
        }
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
        if (role === 'assistant') {
            const trace = cleanToolTrace(candidate.toolTrace);
            if (trace) message.toolTrace = trace;
        }
        if (typeof candidate.confidence === 'number' && candidate.confidence > 0 && candidate.confidence <= 1) {
            message.confidence = candidate.confidence;
        }
        messages.push(message);
    }
    return messages.length ? messages : null;
}
