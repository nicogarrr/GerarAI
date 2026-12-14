'use client';

import { useEffect, useRef, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { Button } from '@/components/ui/button';
import { AiAvailabilityNotice, useAiAvailability } from '@/components/ai/AiAvailabilityNotice';
import {
    getLatestExpertTeamJob,
    startExpertTeamJob,
    type ExpertTeamJob,
} from '@/lib/actions/expert-thesis.actions';
import { useT } from '@/lib/i18n/client';
import { knownQuotaBlock } from '@/lib/ai/availability-reason';

const POLL_MS = 4000;
const MAX_POLL_DELAY_MS = 30_000;
const ACTIVE = new Set(['queued', 'running']);

/**
 * «Generar con expertos»: encola el panel (fundamental, valoración, riesgo,
 * noticias y fiscal si hay posición) y sigue el estado real del trabajo.
 * Sin este botón el panel no tenía disparador en la UI y nunca se pintaba
 * (A21: cero corridas en producción pese a estar encendido).
 */
export default function ExpertTeamRunButton({ ticker, hasRun }: { ticker: string; hasRun: boolean }) {
    const t = useT();
    // R34: misma puerta que generar tesis/debate. Sin ella, con la cuota en
    // pausa el clic encolaba una corrida condenada a fallar y el fallo salía
    // genérico, sin decir que la IA está en pausa ni cuándo vuelve.
    const availability = useAiAvailability('thesis');
    // Misma puerta fail-fast que generar tesis: con la cuota agotada
    // conocida no se encola el panel aunque el degradado traiga respaldo;
    // el aviso de pausa (una vez, deduplicado) dice cuándo vuelve.
    const canStart = availability.canStart && !knownQuotaBlock(availability.status);
    const router = useRouter();
    const [job, setJob] = useState<ExpertTeamJob | null>(null);
    const [error, setError] = useState(false);
    const [pending, startTransition] = useTransition();
    const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const active = job !== null && ACTIVE.has(job.status);

    useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
    useEffect(() => {
        if (!active) return;
        let stopped = false;
        let failures = 0;
        const nextDelay = () => Math.min(MAX_POLL_DELAY_MS, POLL_MS * 2 ** Math.max(0, failures - 1));
        const poll = async () => {
            try {
                const next = await getLatestExpertTeamJob(ticker);
                if (stopped) return;
                failures = 0;
                setError(false);
                setJob(next);
                if (next?.status === 'completed') router.refresh();
            } catch {
                failures += 1;
                if (!stopped) setError(true);
            }
            if (!stopped) timer.current = setTimeout(poll, nextDelay());
        };
        timer.current = setTimeout(poll, POLL_MS);
        return () => { stopped = true; if (timer.current) clearTimeout(timer.current); };
    }, [active, job, ticker, router]);

    const start = () => startTransition(async () => {
        setError(false);
        if (!canStart) return;
        // Preflight fresco: una comprobación anterior al breaker no autoriza.
        const check = await availability.refreshStatus();
        if (check.kind !== 'known' || !check.status.can_start || knownQuotaBlock(check.status)) return;
        try {
            setJob(await startExpertTeamJob(ticker));
        } catch {
            setError(true);
        }
    });

    return (
        <div className="mt-4 space-y-1" data-testid="expert-team-run">
            <AiAvailabilityNotice availability={availability} dedupePriority={1} failFastQuota />
            <Button
                className="w-fit"
                disabled={pending || active || !canStart}
                onClick={start}
                type="button"
                variant={hasRun ? 'outline' : 'default'}
            >
                {hasRun ? t('brain.expertTeam.thesis.regenerate') : t('brain.expertTeam.thesis.generate')}
            </Button>
            <p className="text-xs text-gray-500">{t('brain.expertTeam.thesis.generateHint')}</p>
            {active ? <p className="text-xs text-teal-200" role="status">{t('brain.expertTeam.thesis.running')}</p> : null}
            {job?.status === 'completed' ? (
                <p className="text-xs text-teal-200" role="status">{t('brain.expertTeam.thesis.done')}</p>
            ) : null}
            {job?.status === 'failed' ? (
                <p className="text-xs text-gray-300" role="status">{t('brain.expertTeam.thesis.failed')}</p>
            ) : null}
            {error ? <p className="text-xs text-gray-300" role="alert">{t('brain.expertTeam.thesis.runError')}</p> : null}
        </div>
    );
}
