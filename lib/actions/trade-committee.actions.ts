'use server';

import { researchRequest } from '@/lib/research/client';
import { AppError, isNextRedirectError } from '@/lib/types/errors';

/** Un voto del comité: postura, razón y de dónde sale (LLM o reserva determinista). */
export interface TradeCommitteeVote {
    agent: string; stance: 'favor' | 'contra' | 'abstencion'; reason: string; confidence: number;
    source: 'llm' | 'determinista';
}

export interface TradeCommitteeResult {
    proposal_id: number;
    ticker: string;
    votes: TradeCommitteeVote[];
    tally: { favor: number; contra: number; abstencion: number; deciding: number; favor_ratio: number | null };
    decision: 'tomar' | 'no_tomar' | 'esperar';
    decision_reason: string;
    acta: string;
    llm_calls: number;
    degraded: boolean;
    agents: number;
    model: string | null;
}

export type TradeCommitteeOutcome =
    | { ok: true; committee: TradeCommitteeResult }
    | { ok: false; message: string };

/**
 * Comité de 21 agentes sobre una propuesta simulada
 * (POST /api/paper-trading/proposals/{id}/debate). Solo lee: no ejecuta ni
 * cambia la propuesta. Un 503 (sin cadena gratuita o presupuesto) llega como
 * mensaje visible, nunca como excepción sin explicar.
 */
export async function runTradeCommittee(proposalId: number): Promise<TradeCommitteeOutcome> {
    if (!Number.isSafeInteger(proposalId) || proposalId < 1) return { ok: false, message: 'Propuesta no válida.' };
    try {
        // El debate encadena 3 lotes de votos + juez con 90 s por fase en el
        // backend: el plazo global de 15 s del cliente lo cortaría a la mitad.
        const committee = await researchRequest<TradeCommitteeResult>(
            `/api/paper-trading/proposals/${proposalId}/debate`,
            { method: 'POST', timeoutMs: 120_000 },
        );
        return { ok: true, committee };
    } catch (error) {
        if (isNextRedirectError(error)) throw error;
        if (error instanceof AppError) return { ok: false, message: error.message };
        return { ok: false, message: 'El comité no pudo reunirse.' };
    }
}
