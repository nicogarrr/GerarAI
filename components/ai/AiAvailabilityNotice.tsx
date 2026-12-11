'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchAiAvailability } from '@/lib/ai/ai-availability-fetch';
import type { AiAvailability, AiFeature } from '@/lib/actions/ai-availability.actions';
import { useLocale, useT } from '@/lib/i18n/client';
import { aiAvailabilityReasonKey } from '@/lib/ai/availability-reason';
import type { TranslateFn } from '@/lib/i18n/translate';

export type AiAvailabilityBlocks = Map<AiFeature, AiAvailability>;

type AvailabilityCheck =
    | { kind: 'known'; status: AiAvailability }
    | { kind: 'unreachable'; lastBlock: AiAvailability | null }
    | { kind: 'superseded' };

type AvailabilitySnapshot = {
    feature: AiFeature;
    status: AiAvailability | null;
    failed: boolean;
    checking: boolean;
    // Hora de la última lectura completada (conocida o fallida con bloqueo
    // retenido; nunca de una lectura superada por otra más reciente). Sin
    // ella, pulsar «Actualizar estado» con el mismo resultado no dejaba
    // ninguna constancia visible de que la comprobación se hizo.
    checkedAt: number | null;
};

export function useAiAvailability(feature: AiFeature, sharedBlocks?: AiAvailabilityBlocks) {
    const [snapshot, setSnapshot] = useState<AvailabilitySnapshot | null>(null);
    const localBlocks = useRef<AiAvailabilityBlocks>(new Map());
    const request = useRef(0);
    const refreshStatus = useCallback(async (): Promise<AvailabilityCheck> => {
        const seq = ++request.current;
        const blocks = sharedBlocks ?? localBlocks.current;
        const retained = blocks.get(feature) ?? null;
        const isCurrent = () => seq === request.current;
        setSnapshot(previous => ({
            feature, status: previous?.feature === feature ? previous.status : retained,
            checking: true, failed: false,
            checkedAt: previous?.feature === feature ? previous.checkedAt ?? null : null,
        }));
        try {
            const next = await fetchAiAvailability(feature);
            if (!isCurrent()) return { kind: 'superseded' };
            if (next.can_start) blocks.delete(feature);
            else blocks.set(feature, next);
            setSnapshot({ feature, status: next, failed: false, checking: false, checkedAt: Date.now() });
            return { kind: 'known', status: next };
        } catch {
            if (!isCurrent()) return { kind: 'superseded' };
            // Una lectura fallida nunca levanta un bloqueo confirmado. El
            // tiempo sugerido no es autorización; solo lo es otra lectura.
            const lastBlock = blocks.get(feature) ?? null;
            setSnapshot({ feature, status: lastBlock, failed: true, checking: false, checkedAt: Date.now() });
            return { kind: 'unreachable', lastBlock };
        }
    }, [feature, sharedBlocks]);
    const refresh = useCallback(async () => {
        const check = await refreshStatus();
        return check.kind === 'known' && check.status.can_start;
    }, [refreshStatus]);
    useEffect(() => {
        void refresh();
        return () => { request.current += 1; };
    }, [refresh]);
    const current = snapshot?.feature === feature ? snapshot : null;
    const status = current?.status ?? null;
    const failed = current?.failed ?? false;
    const checking = current?.checking ?? true;
    const checkedAt = current?.checkedAt ?? null;
    return { status, failed, checking, checkedAt, canStart: !checking && status?.can_start === true, refresh, refreshStatus };
}

/**
 * Espera del bloqueo en lenguaje humano: el backend devuelve segundos y
 * «Espera al menos 70.682 s» (~19,6 h) no se entiende. Por debajo de 2
 * minutos los segundos exactos sí se entienden. Las unidades grandes se
 * redondean hacia arriba para no adelantar el reintento al mínimo real.
 */
export function aiWaitCopy(t: TranslateFn, seconds: number): string {
    if (seconds >= 3600) {
        const hours = Math.max(1, Math.ceil(seconds / 3600));
        return hours === 1 ? t('brain.aiAvailability.waitHour') : t('brain.aiAvailability.waitHours', { hours });
    }
    if (seconds >= 120) {
        const minutes = Math.max(1, Math.ceil(seconds / 60));
        return minutes === 1 ? t('brain.aiAvailability.waitMinute') : t('brain.aiAvailability.waitMinutes', { minutes });
    }
    return t('brain.aiAvailability.wait', { seconds: Math.ceil(seconds) });
}

export function AiAvailabilityNotice({ availability }: { availability: ReturnType<typeof useAiAvailability> }) {
    const t = useT();
    const locale = useLocale();
    const { status, checking, failed, refresh, checkedAt } = availability;
    const labels = {
        checking: 'brain.aiAvailability.checking', unknown: 'brain.aiAvailability.unknown',
        off: 'brain.aiAvailability.off', paused: 'brain.aiAvailability.paused',
        degraded: 'brain.aiAvailability.degraded', unverified: 'brain.aiAvailability.unverified',
    } as const;
    const key = checking ? 'checking' : status?.state ?? 'unknown';
    const reasonKey = !checking && status ? aiAvailabilityReasonKey(status) : null;
    // Constancia de la última comprobación: si el resultado no cambia, la
    // hora es la única diferencia visible tras pulsar «Actualizar estado».
    // Durante la comprobación manda el «Comprobando…», no la hora anterior.
    const checkedAtText = !checking && checkedAt
        ? new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(checkedAt))
        : null;
    return <div className="w-full rounded-md border border-amber-800/50 bg-amber-950/20 px-3 py-2 text-xs leading-5 text-amber-100">
        <div role="status" aria-live="polite">
            <p>{t(labels[key])}{reasonKey ? ` ${t(reasonKey)}` : null}</p>
            {failed && !checking && status ? <p>{t('brain.aiAvailability.refreshFailedBlocked')}</p> : null}
        </div>
        {failed && !checking ? <p>{t('brain.aiAvailability.checkFailedHint')}</p> : null}
        {!checking && !failed && status?.state === 'paused' && status.retry_after_seconds ? <p>{aiWaitCopy(t, status.retry_after_seconds)}</p> : null}
        <p className="mt-1 text-amber-100/70">{t('brain.aiAvailability.localOnly')}</p>
        {checkedAtText ? <p className="text-amber-100/70">{t('brain.aiAvailability.checkedAt', { time: checkedAtText })}</p> : null}
        <button type="button" disabled={checking} className="relative mt-1 inline-flex min-h-11 min-w-11 items-center underline underline-offset-2 before:absolute before:-inset-3 before:content-[''] disabled:opacity-50 sm:min-h-9" onClick={() => { void refresh(); }}>{t('brain.aiAvailability.refresh')}</button>
    </div>;
}
