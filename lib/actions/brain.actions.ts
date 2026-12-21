'use server';

import { getAiAvailability } from '@/lib/actions/ai-availability.actions';
import { knownQuotaBlock, knownQuotaResetAt } from '@/lib/ai/availability-reason';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { trimBrainHistory, type BrainHistoryTurn } from '@/lib/brain/history';
import type { BrainPageContext } from '@/lib/brain/page-context';
import type { ProposedActionTarget } from '@/lib/brain/proposed-actions';
import { toPortfolioChatCitations } from '@/lib/chat/citations';
import { expertTeamFallbackFromResponse, expertTeamFromResponse, expertTeamSummaryFromResponse, expertTeamTimeoutsFromResponse } from '@/lib/chat/expert-team';
import { requestLocale } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { AppError, AuthorizationError, ExternalAPIError, ValidationError } from '@/lib/types/errors';

type ResearchChatResponse = {
    answer: string;
    blocked: boolean;
    proposed_actions: string[];
    /** Destinos ejecutables de `proposed_actions` (misma etiqueta). */
    proposed_action_targets?: ProposedActionTarget[] | null;
    /** Confianza 0-1 de la respuesta; 0 o ausente = no calculada. */
    confidence?: number | null;
    /** Riesgos tipados derivados en servidor de la evidencia (A19). */
    risks?: Array<{ kind: string; detail: string }> | null;
    /** Traza de herramientas: que se llamo, con que y que salio. */
    tool_trace?: Array<{ tool: string; arguments?: unknown; result?: string; status?: string }> | null;
    model?: string | null;
    llm_trace?: unknown;
    context?: {
        path: string;
        label: string;
        ticker: string | null;
        company_name: string | null;
        company_resolved: boolean;
        view_used?: boolean | null;
    } | null;
    sources: Array<{
        type: string;
        id: number | string | null;
        title: string;
        document_id?: number | null;
        page_number?: number | null;
        chunk_index?: number | null;
        source_type?: string | null;
        [key: string]: unknown;
    }>;
};

// El motor también comunica la saturación y el fin del plazo con HTTP
// 200. No clasificar por el texto ni por «fallback»: si se agotó el tiempo
// del RAG, el motor puede devolver una respuesta determinista válida con
// el mismo fallback_reason, pero sin el deadline_seconds del aviso final.
function isUnavailableNotice({ model, llm_trace, sources }: ResearchChatResponse) {
    if (!llm_trace || typeof llm_trace !== 'object' || sources.length) return false;
    const trace = llm_trace as Record<string, unknown>;
    if (model === 'hy4-flash-free') return trace.path === 'hy4_blocked';
    if (model !== 'deterministic' || trace.fallback !== true) return false;
    return trace.path === 'chat_busy' || trace.path === 'chat_hard_deadline'
        || (trace.fallback_reason === 'chat_total_deadline' && typeof trace.deadline_seconds === 'number');
}

export type BrainToolTraceEntry = {
    tool: string;
    arguments: Record<string, unknown>;
    result: string;
    status: string;
};

/**
 * Etiqueta legible de una herramienta de la traza. El backend ya manda
 * etiquetas, pero una respuesta antigua o un nombre interno
 * (`ruta:portfolio_theses`, `fuentes_citadas`) nunca se pinta en crudo.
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

/** Traza de herramientas saneada: forma tipada, acotada, sin secretos. */
function sanitizeToolTrace(raw: unknown): BrainToolTraceEntry[] {
    if (!Array.isArray(raw)) return [];
    const entries: BrainToolTraceEntry[] = [];
    for (const item of raw.slice(0, 12)) {
        if (typeof item !== 'object' || item === null) continue;
        const entry = item as Record<string, unknown>;
        if (typeof entry.tool !== 'string' || !entry.tool.trim()) continue;
        const args: Record<string, unknown> = {};
        if (typeof entry.arguments === 'object' && entry.arguments !== null) {
            for (const [key, value] of Object.entries(entry.arguments as Record<string, unknown>).slice(0, 12)) {
                if (/token|secret|password|api[_-]?key|authorization/i.test(key)) continue;
                args[key.slice(0, 60)] = typeof value === 'string' ? value.slice(0, 240) : value;
            }
        }
        entries.push({
            tool: toolTraceLabel(entry.tool),
            arguments: args,
            result: typeof entry.result === 'string' ? entry.result.slice(0, 240) : '',
            status: typeof entry.status === 'string' ? entry.status.slice(0, 20) : 'ok',
        });
    }
    return entries;
}

/**
 * Cerebro global de GerarAI (SOLO LECTURA): una sola acción para el chat
 * montado en el layout. El contexto de página ("Viendo X") viaja como texto
 * y se resuelve en servidor; la respuesta lo devuelve ya resuelto para la
 * pastilla. Las rutas degradadas hablan castellano.
 */
export async function chatWithPortfolio(
    query: string,
    userId: string,
    page?: BrainPageContext | null,
    history?: BrainHistoryTurn[] | null,
    model?: 'hy4-flash-free',
) {
    const user = await requireAuthenticatedUser();
    if (userId !== user.id) {
        throw new AuthorizationError('Cannot access another user portfolio');
    }
    const question = query.trim();
    if (question.length < 3) {
        throw new ValidationError('Escribe una pregunta de al menos 3 caracteres', 'query');
    }
    if (model !== undefined && model !== 'hy4-flash-free') {
        throw new ValidationError('Modelo no válido', 'model');
    }
    // Fail-fast honesto (móvil, 2026-12-14): con la cuota del proveedor
    // agotada, incluso sin fecha, no se llama al proveedor ni
    // se espera a que la cadena de respaldos agote su plazo (>20 s y error
    // genérico). El panel ya bloquea el envío con ese estado; esta puerta
    // cubre la prelectura fallida del cliente y cualquier otro llamante.
    // El modelo gratuito elegido en Ajustes no depende de esa cuota.
    // Si la disponibilidad no se puede leer, decide el endpoint de chat
    // como hasta ahora: no se inventa un bloqueo.
    if (!model) {
        const availability = await getAiAvailability('chat').catch(() => null);
        const quotaExhausted = knownQuotaBlock(availability);
        if (availability && (quotaExhausted || !availability.can_start)) {
            return {
                success: false,
                message: quotaExhausted
                    ? 'Cuota del proveedor de IA agotada.'
                    : availability.state === 'off'
                        ? 'IA desactivada para esta función. Puedes seguir viendo los datos guardados.'
                        : 'IA en pausa.',
                transportFailed: false,
                rateLimited: quotaExhausted,
                quotaExhausted,
                quotaResetsAt: knownQuotaResetAt(availability),
                retryAfterSeconds: availability.retry_after_seconds,
                proposedActions: [],
                proposedActionTargets: [],
                confidence: null,
                risks: [],
                toolTrace: [],
                citations: [],
                context: null,
            };
        }
    }
    let response: ResearchChatResponse;
    try {
        response = await researchRequest<ResearchChatResponse>('/api/chat', {
            method: 'POST',
            // Idioma de Ajustes → Idioma: las respuestas fijas del chat (posición,
            // coste medio, peso, rentabilidad) salen en ese idioma cuando el motor
            // tiene activa la generación multidioma; si no, en español como siempre.
            headers: { 'x-gerarai-language': await requestLocale() },
            body: jsonBody({ question, scope: 'portfolio', ticker: null, page: page ?? null, history: trimBrainHistory(history), ...(model ? { model } : {}) }),
        });
    } catch (error) {
        // Return known transport errors as data: Next hides server exception
        // details in production, so the browser cannot classify a timeout.
        // Clasificar solo estados HTTP conocidos, nunca devolver el detalle
        // del backend: puede incluir diagnósticos internos. Auth y validación
        // siguen propagándose y no se presentan como falta de datos.
        const httpMessage = error instanceof AppError && error.code === 'RESEARCH_API_ERROR'
            ? error.statusCode === 429
                ? 'Hay demasiadas consultas ahora. Reinténtalo más tarde.'
                : error.statusCode === 504
                    ? 'La respuesta tarda más de lo normal. Reinténtalo más tarde.'
                    : error.statusCode === 502 || error.statusCode === 503
                        ? 'El asistente no está disponible ahora. Reinténtalo más tarde.'
                        : null
            : null;
        if (!httpMessage && !(error instanceof ExternalAPIError)) throw error;
        const timedOut = error instanceof ExternalAPIError
            && error.originalError instanceof DOMException
            && error.originalError.name === 'TimeoutError';
        // 429 con el chat ya lanzado: propaga el motivo y la espera real a
        // la burbuja, en vez del genérico. El detalle 429 del backend es
        // genérico ("Rate limited by upstream provider"), así que el motivo
        // se lee de la disponibilidad, que sí distingue cuota (breaker) de
        // rate limit; la espera es la del breaker, o la de la cabecera
        // Retry-After. Sin disponibilidad no se inventa el motivo.
        let rateLimited = false;
        let quotaExhausted = false;
        let quotaResetsAt: string | null = null;
        let retryAfterSeconds: number | null = null;
        if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR' && error.statusCode === 429) {
            rateLimited = true;
            retryAfterSeconds = researchRateLimitWaitSeconds(error);
            // Hy4 usa otra ruta: su 429 no hereda la cuota ni la espera
            // del proveedor por defecto.
            if (!model) {
                const availability = await getAiAvailability('chat').catch(() => null);
                if (availability?.feature === 'chat') {
                    quotaExhausted = knownQuotaBlock(availability);
                    quotaResetsAt = knownQuotaResetAt(availability);
                    if (availability.retry_after_seconds && availability.retry_after_seconds > 0) {
                        retryAfterSeconds = Math.max(retryAfterSeconds ?? 0, availability.retry_after_seconds);
                    }
                }
            }
        }
        return {
            success: false,
            message: httpMessage ?? (timedOut
                ? 'La respuesta tarda más de lo normal. Reinténtalo en unos segundos.'
                : 'El asistente no está disponible ahora. Reinténtalo en unos segundos.'),
            transportFailed: true,
            rateLimited,
            quotaExhausted,
            quotaResetsAt,
            retryAfterSeconds,
            proposedActions: [],
            proposedActionTargets: [],
            confidence: null,
            risks: [],
            toolTrace: [],
            citations: [],
            context: null,
        };
    }
    return {
        success: !response.blocked && !isUnavailableNotice(response),
        message: response.answer,
        transportFailed: false,
        rateLimited: false,
        quotaExhausted: false,
        quotaResetsAt: null,
        retryAfterSeconds: null,
        proposedActions: response.proposed_actions,
        proposedActionTargets: response.proposed_action_targets ?? [],
        // 0 o ausente = el backend no calculó confianza: el panel no muestra
        // ningún número en ese caso, en vez de inventar un «0 %».
        confidence: typeof response.confidence === 'number' && response.confidence > 0
            ? response.confidence
            : null,
        risks: Array.isArray(response.risks)
            ? response.risks.filter((risk) => risk && typeof risk.detail === 'string' && risk.detail)
            : [],
        toolTrace: sanitizeToolTrace(response.tool_trace),
        citations: toPortfolioChatCitations(response.sources),
        // Equipo de expertos (flag del motor, apagado por defecto): quién respondió.
        experts: expertTeamFromResponse(response),
        expertsTimedOut: expertTeamTimeoutsFromResponse(response),
        expertSummary: expertTeamSummaryFromResponse(response),
        expertFallback: expertTeamFallbackFromResponse(response),
        context: response.context ?? null,
    };
}
