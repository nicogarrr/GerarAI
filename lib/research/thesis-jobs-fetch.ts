import type { ThesisJobStatus } from '@/lib/actions/thesis-jobs.actions';

/**
 * Último job de tesis de la ficha (GET /api/companies/[ticker]/thesis-jobs/latest,
 * antes server action en serie en la cadena de montaje). Un fallo HTTP o de
 * sección LANZA: el botón entra en recuperación, igual que cuando la action
 * rechazaba. `null` es «sin job», un dato honesto, no un fallo.
 *
 * Plazo cliente de 25 s (A15): supera el peor caso del servidor
 * (researchRequest global 15 s + reintento acotado 1+8 s) y solo corta un
 * Next/proxy colgado, que sin signal dejaba el botón en espera para
 * siempre. Mismo criterio que ai-availability-fetch.
 */
const THESIS_JOB_TIMEOUT_MS = 25_000;
export async function fetchLatestThesisJob(ticker: string): Promise<ThesisJobStatus | null> {
    const res = await fetch(`/api/companies/${encodeURIComponent(ticker)}/thesis-jobs/latest`, { cache: 'no-store', signal: AbortSignal.timeout(THESIS_JOB_TIMEOUT_MS) });
    if (!res.ok) throw new Error(`thesis_job_latest_http_${res.status}`);
    const body = (await res.json()) as { data: ThesisJobStatus | null; error: string | null };
    if (body.error) throw new Error(body.error);
    return body.data;
}
