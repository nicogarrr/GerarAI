'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import type { components } from '@/lib/research/openapi.generated';

export type ExpertThesis = components['schemas']['ExpertThesisOut'];

export type ExpertThesisRead = { thesis: ExpertThesis | null; available: boolean };

/**
 * Última tesis guardada del equipo de expertos para un ticker. El backend
 * responde 404 «Expert team is off» con EXPERT_TEAM_ENABLED apagado y null
 * si no hay ninguna: apagado = sección oculta (no se anuncia), sin
 * corridas = estado vacío con botón. Ante cualquier otro fallo tampoco
 * se muestra (capa opcional; nunca rompe la tesis de siempre).
 */
export async function getExpertThesis(ticker: string, run?: number | null): Promise<ExpertThesisRead> {
    const encoded = encodeURIComponent(ticker.trim().toUpperCase());
    if (!encoded) return { thesis: null, available: false };
    // `run`: abrir entera una corrida anterior (solo las tuyas; si no existe, 404 → null).
    const query = run && Number.isSafeInteger(run) && run > 0 ? `?run=${run}` : '';
    try {
        const data = await researchRequest<ExpertThesis | null>(`/api/thesis/${encoded}/experts${query}`, { cache: 'no-store' });
        return { thesis: data && Array.isArray(data.sections) ? data : null, available: true };
    } catch (error) {
        const off = error instanceof AppError && error.statusCode === 404 && error.message === 'Expert team is off';
        return { thesis: null, available: !off && Boolean(run) };
    }
}

/** Estado honesto de la corrida del panel de expertos (sin ETA). */
export type ExpertTeamJob = {
    id: number;
    status: 'queued' | 'running' | 'completed' | 'failed' | string;
    ticker?: string | null;
    plan?: string[];
    answered?: string[];
    thesis_version_id?: number | null;
    finished_at?: string | null;
};

function cleanTicker(ticker: string): string {
    const clean = ticker.trim().toUpperCase();
    if (!/^[A-Z0-9.\-]{1,20}$/.test(clean)) throw new Error('Ticker no válido');
    return clean;
}

/** POST /api/thesis/{t}/experts/run — encola el panel de expertos (404 si está apagado). */
export async function startExpertTeamJob(ticker: string): Promise<ExpertTeamJob | null> {
    await requireAuthenticatedUser();
    const response = await researchRequest<{ job: ExpertTeamJob | null }>(
        `/api/thesis/${encodeURIComponent(cleanTicker(ticker))}/experts/run`,
        { method: 'POST' },
    );
    return response.job;
}

/** GET /api/thesis/{t}/experts/job — última corrida del panel, o null si no hay. */
export async function getLatestExpertTeamJob(ticker: string): Promise<ExpertTeamJob | null> {
    await requireAuthenticatedUser();
    const response = await researchRequest<{ job: ExpertTeamJob | null }>(
        `/api/thesis/${encodeURIComponent(cleanTicker(ticker))}/experts/job`,
        { cache: 'no-store' },
    );
    return response.job;
}
