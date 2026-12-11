'use server';

import { researchRequest } from '@/lib/research/client';
import { AppError, isNextRedirectError } from '@/lib/types/errors';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';

export interface PaperTradeView {
    id: number; ticker: string; direction: 'long' | 'short'; horizon: 'short' | 'five_years';
    thesis: string; conviction: string; proposed_entry: string; stop: string; target: string;
    quantity?: string; price_source?: string | null; inference_basis: string; status: string; currency: string | null; created_at: string;
    entry_price: string | null; exit_price: string | null; mark_price: string | null;
    mark_at: string | null; entry_at: string | null; exit_at: string | null;
    realized_pnl: string | null; unrealized_pnl: string | null; close_reason: string | null;
    realized_pnl_net?: string | null; unrealized_pnl_net?: string | null;
    entry_fee?: string | null; exit_fee?: string | null;
    cost_label?: string | null; cost_assumption_version?: string | null;
    dividends_total?: string | null; dividends_count?: number | null;
    dividends_uncertain?: number | null; dividends_wrong_currency?: number | null;
    dividends_source?: string | null;
    split_adjustments?: number | null; last_corporate_action?: string | null;
    corporate_action_warning?: string | null;
    /** Tesis vigente del tenant al crear la propuesta (null = no había). */
    thesis_version_id?: number | null;
    thesis_anchor?: PaperThesisAnchor | null;
}
/** Versión de tesis anclada y si existe una más nueva para la misma empresa. */
export interface PaperThesisAnchor {
    id: number; version: number; created_at: string | null; latest_version: number; superseded: boolean;
}
export interface PaperCalibration {
    base: string; calculado_en: string; propuestas_llm: number; cerradas_con_resultado: number;
    muestra_insuficiente: boolean; minimo_cerradas: number; aviso: string | null;
    brier: number | null; brier_referencia_sin_informacion: number | null;
    bins: Array<{ rango: string; cerradas: number; conviction_media: number | null;
        tasa_acierto: number | null; hueco: number | null; aviso: string | null }>;
}
export interface PaperScore {
    calibracion?: PaperCalibration;
    groups: Array<{ horizon: string; currency: string; proposals: number; closed: number;
        open: number; wins: number; losses: number; flat: number; hit_rate: number | null;
        realized_pnl: string | null; unrealized_pnl: string | null; missing_marks: number;
        closed_net?: number; hit_rate_net?: number | null; realized_pnl_net?: string | null;
        closed_distorted?: number }>;
}
export type PaperState = { trades: PaperTradeView[]; score: PaperScore; error?: string };

export type PaperFeedResult = { success: true } | { success: false; message: string };

/** Encola un lote de propuestas simuladas del modelo (202; cuota diaria compartida). */
export async function feedPaperProposalsNow(): Promise<PaperFeedResult> {
    try {
        await researchRequest('/api/paper-trading/feed', { method: 'POST' });
        return { success: true };
    } catch (error) {
        console.error('feedPaperProposalsNow error:', error);
        return { success: false, message: error instanceof AppError ? await backendMessageForRequest(error.message) : 'No se pudo encolar la generación.' };
    }
}

/**
 * Operaciones simuladas de UNA empresa para su ficha. El backend filtra por ticker; la
 * ficha vuelve a filtrar por si responde un backend anterior al filtro. Un fallo
 * se devuelve como error visible, nunca como lista vacía.
 */
export async function getCompanyPaperTrades(ticker: string): Promise<{ trades: PaperTradeView[]; error?: string }> {
    try {
        const params = new URLSearchParams({ ticker, limit: '20' });
        return { trades: await researchRequest<PaperTradeView[]>(`/api/paper-trading/proposals?${params}`) };
    } catch (error) {
        if (error instanceof AppError && [401, 403].includes(error.statusCode ?? 0)) throw error;
        return { trades: [], error: 'No se pudieron cargar las operaciones simuladas.' };
    }
}

export async function getPaperTrading(): Promise<PaperState> {
    try {
        const [trades, score] = await Promise.all([
            researchRequest<PaperTradeView[]>('/api/paper-trading/proposals'),
            researchRequest<PaperScore>('/api/paper-trading/scoreboard'),
        ]);
        return { trades, score };
    } catch (error) {
        if (error instanceof AppError && ['EXTERNAL_API_ERROR', 'RESEARCH_API_ERROR'].includes(error.code) && ![401, 403].includes(error.statusCode ?? 0)) {
            return { trades: [], score: { groups: [] }, error: 'No se pudo cargar la cartera simulada.' };
        }
        throw error;
    }
}

type PaperCloseFailure = 'price_unavailable' | 'quote_not_after_entry' | 'unknown';
export type PaperCloseResult = { success: true; trade: PaperTradeView } | { success: false; reason: PaperCloseFailure };

/**
 * Cierra a mano una propuesta abierta (POST /api/paper-trading/proposals/{id}/close):
 * el backend refresca la cotizacion, exige precio real posterior a la entrada y
 * cierra con motivo "manual". Idempotente en la practica: si ya estaba cerrada,
 * devuelve la operacion tal cual. Un 409 (sin precio real para cerrar) llega
 * como mensaje, nunca como excepcion sin explicar.
 */
export async function closePaperProposal(proposalId: number): Promise<PaperCloseResult> {
    if (!Number.isSafeInteger(proposalId) || proposalId < 1) return { success: false, reason: 'unknown' };
    try {
        const trade = await researchRequest<PaperTradeView>(`/api/paper-trading/proposals/${proposalId}/close`, { method: 'POST' });
        return { success: true, trade };
    } catch (error) {
        if (isNextRedirectError(error)) throw error;
        if (error instanceof AppError && error.statusCode === 409) {
            const detail = error.message.trim().replace(/[.!]$/, '').toLowerCase();
            if (['sin precio real reciente para cerrar', 'no recent real price to close', 'no_real_price_to_close'].includes(detail)) return { success: false, reason: 'price_unavailable' };
            if (['falta una cotización posterior a la entrada', 'missing a quote after the entry', 'missing_quote_after_entry'].includes(detail)) return { success: false, reason: 'quote_not_after_entry' };
        }
        return { success: false, reason: 'unknown' };
    }
}
