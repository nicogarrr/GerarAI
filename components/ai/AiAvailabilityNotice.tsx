'use client';
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { fetchAiAvailability } from '@/lib/ai/ai-availability-fetch';
import type { AiAvailability, AiFeature } from '@/lib/actions/ai-availability.actions';
import { useLocale, useT } from '@/lib/i18n/client';
import { aiAvailabilityReasonKey, knownQuotaBlock, knownQuotaResetAt } from '@/lib/ai/availability-reason';
import { Info } from 'lucide-react';
import type { TranslateFn } from '@/lib/i18n/translate';

export type AiAvailabilityBlocks = Map<AiFeature, AiAvailability>;

/** Lo que devuelve el hook: una sola instancia por lista, repartida hacia abajo. */
export type AiAvailabilityHandle = ReturnType<typeof useAiAvailability>;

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
    // ella, pulsar «Volver a comprobar» con el mismo resultado no dejaba
    // ninguna constancia visible de que la comprobación se hizo.
    completedCheck: { at: number; result: 'known' | 'unreachable' } | null;
};

export function useAiAvailability(feature: AiFeature, sharedBlocks?: AiAvailabilityBlocks) {
    // Reapertura inmediata: un bloqueo ya confirmado en esta sesión (p. ej.
    // la pausa por cuota) se pinta en el primer render, sin pasar por
    // «comprobando» mientras se relee el estado en segundo plano.
    const [snapshot, setSnapshot] = useState<AvailabilitySnapshot | null>(() => {
        const retained = sharedBlocks?.get(feature);
        return retained ? { feature, status: retained, failed: false, checking: true, completedCheck: null } : null;
    });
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
            completedCheck: previous?.feature === feature ? previous.completedCheck : null,
        }));
        try {
            const next = await fetchAiAvailability(feature);
            if (!isCurrent()) return { kind: 'superseded' };
            if (next.can_start) blocks.delete(feature);
            else blocks.set(feature, next);
            setSnapshot({ feature, status: next, failed: false, checking: false, completedCheck: { at: Date.now(), result: 'known' } });
            return { kind: 'known', status: next };
        } catch {
            if (!isCurrent()) return { kind: 'superseded' };
            // Una lectura fallida nunca levanta un bloqueo confirmado. El
            // tiempo sugerido no es autorización; solo lo es otra lectura.
            const lastBlock = blocks.get(feature) ?? null;
            setSnapshot({ feature, status: lastBlock, failed: true, checking: false, completedCheck: { at: Date.now(), result: 'unreachable' } });
            return { kind: 'unreachable', lastBlock };
        }
    }, [feature, sharedBlocks]);
    // La acción de chat ya consultó el estado tras un 429. Reutiliza esa
    // pausa confirmada sin otro GET ni otro envío; solo una lectura la levanta.
    const recordQuotaPause = useCallback((wait: number | null, resetsAt: string | null) => {
        const status: AiAvailability = {
            feature, state: 'paused', can_start: false, reason: 'quota',
            retry_after_seconds: wait, resets_at: resetsAt, provider: null,
        };
        request.current += 1;
        (sharedBlocks ?? localBlocks.current).set(feature, status);
        setSnapshot({ feature, status, failed: false, checking: false, completedCheck: { at: Date.now(), result: 'known' } });
    }, [feature, sharedBlocks]);
    const refresh = useCallback(async () => {
        const check = await refreshStatus();
        return check.kind === 'known' && check.status.can_start;
    }, [refreshStatus]);
    useEffect(() => {
        void refresh();
        return () => { request.current += 1; };
    }, [refresh]);
    // A16 cerebro (H4 de A15): una superficie ya abierta a través de la
    // renovación de cuota seguía bloqueada hasta pulsar «Volver a comprobar»
    // o reabrir — el domingo a la hora del reset parecía que la pausa
    // seguía. Al cumplirse la espera conocida (fecha de renovación o
    // retry_after) se relee el estado una vez, sin gastar modelos: si la
    // cuota volvió, se desbloquea solo; si no, el nuevo estado trae su
    // nueva espera y se programa la siguiente. Solo en pausa/degradado con
    // espera finita y razonable: la cuota mensual puede renovarse a ~11 días
    // (tope 20 días, por debajo del desbordamiento de setTimeout ~24,8).
    const knownStatus = snapshot?.feature === feature ? snapshot.status : null;
    const wakeAt = (() => {
        if (!knownStatus || (knownStatus.state !== 'paused' && knownStatus.state !== 'degraded')) return null;
        const resets = knownStatus.resets_at ? new Date(knownStatus.resets_at).getTime() : NaN;
        // Una fecha de renovación ya pasada al leer el estado (caché de uso
        // vieja con el breaker aún en pausa) no debe tapar el retry_after:
        // con ella como única espera el delay salía <= 0 y nunca se
        // programaba la relectura. Solo manda si aún era futura al leer.
        if (Number.isFinite(resets) && resets > (snapshot?.completedCheck?.at ?? 0)) return resets;
        return knownStatus.retry_after_seconds && snapshot?.completedCheck
            ? snapshot.completedCheck.at + knownStatus.retry_after_seconds * 1000
            : null;
    })();
    useEffect(() => {
        if (wakeAt == null) return;
        const delay = wakeAt - Date.now();
        if (delay <= 0 || delay > 20 * 24 * 3600 * 1000) return;
        // +2 s de margen: releer justo en el borde puede pillar el breaker
        // aún vigente por relojes desalineados.
        const timer = setTimeout(() => { void refresh(); }, delay + 2000);
        return () => clearTimeout(timer);
    }, [wakeAt, refresh]);
    const current = snapshot?.feature === feature ? snapshot : null;
    const status = current?.status ?? null;
    const failed = current?.failed ?? false;
    const checking = current?.checking ?? true;
    const completedCheck = current?.completedCheck ?? null;
    // Watchdog anti-«comprobando» infinito: la lectura ya tiene timeout de
    // 10 s (ai-availability-fetch), pero si aun así no se resuelve (proxy
    // que retiene el cuerpo, pestaña congelada al despertar), a los 12 s el
    // estado pasa a «no se pudo comprobar» conservando el último bloqueo
    // confirmado y con «Volver a comprobar» operativo. La respuesta tardía
    // se descarta por secuencia, como cualquier lectura superada.
    useEffect(() => {
        if (!checking) return;
        const timer = setTimeout(() => {
            request.current += 1;
            setSnapshot(previous => {
                if (previous?.feature === feature && !previous.checking) return previous;
                const retained = previous?.feature === feature
                    ? previous.status
                    : (sharedBlocks ?? localBlocks.current).get(feature) ?? null;
                return {
                    feature, status: retained, failed: true, checking: false,
                    completedCheck: { at: Date.now(), result: 'unreachable' },
                };
            });
        }, 12_000);
        return () => clearTimeout(timer);
    }, [checking, feature, sharedBlocks]);
    return { status, failed, checking, completedCheck, canStart: !checking && status?.can_start === true, refresh, refreshStatus, recordQuotaPause };
}

/**
 * Espera del bloqueo en lenguaje humano: el backend devuelve segundos y
 * «Espera al menos 70.682 s» (~19,6 h) no se entiende. Por debajo de 2
 * minutos los segundos exactos sí se entienden. Las unidades grandes se
 * redondean hacia arriba para no adelantar el reintento al mínimo real.
 */
export function aiWaitCopy(t: TranslateFn, seconds: number): string {
    if (seconds >= 48 * 3600) {
        const days = Math.max(2, Math.ceil(seconds / 86400));
        return t('brain.aiAvailability.waitDays', { days });
    }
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

/**
 * Fecha real de renovación de la cuota (A13-H1): «domingo, 13 dic, 01:00».
 * null si la fecha es ilegible o ya pasó: el aviso cae al fallback de
 * espera del breaker, nunca inventa una fecha.
 */
export function aiResetsAtCopy(t: TranslateFn, locale: string, resetsAt: string | null): string | null {
    if (!resetsAt) return null;
    const moment = new Date(resetsAt);
    if (Number.isNaN(moment.getTime()) || moment.getTime() <= Date.now()) return null;
    const date = new Intl.DateTimeFormat(locale, { weekday: 'long', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(moment);
    return t('brain.aiAvailability.resetsAt', { date });
}

/**
 * Un solo aviso idéntico por pantalla (duplicados 13-dic-2026): la ficha de
 * tesis monta este cartel en generar tesis, debate e inferir insumos, y con
 * la cuota en pausa salía tres veces palabra por palabra. Cada instancia se
 * registra con la identidad de su texto (estado + motivo + renovación); se
 * pinta solo la ganadora: mayor `dedupePriority` (el panel del Cerebro, que
 * flota sobre la página) y, a igualdad, la primera montada. Al desmontar la
 * ganadora, la siguiente vuelve a pintarse. Estados o motivos distintos no
 * se tapan entre sí.
 */
type NoticeSlot = { id: symbol; priority: number; seq: number };
const noticeSlots = new Map<string, NoticeSlot[]>();
const noticeListeners = new Set<() => void>();
let noticeSeq = 0;
function notifyNoticeSlots() { for (const listener of noticeListeners) listener(); }
function subscribeNoticeSlots(listener: () => void) {
    noticeListeners.add(listener);
    return () => { noticeListeners.delete(listener); };
}
function useNoticeSlot(identity: string, priority: number): boolean {
    const [id] = useState(() => Symbol('ai-availability-notice'));
    useEffect(() => {
        const slot: NoticeSlot = { id, priority, seq: noticeSeq++ };
        const slots = noticeSlots.get(identity) ?? [];
        slots.push(slot);
        noticeSlots.set(identity, slots);
        notifyNoticeSlots();
        return () => {
            const current = noticeSlots.get(identity) ?? [];
            const next = current.filter((entry) => entry.id !== id);
            if (next.length > 0) noticeSlots.set(identity, next);
            else noticeSlots.delete(identity);
            notifyNoticeSlots();
        };
    }, [identity, priority, id]);
    return useSyncExternalStore(subscribeNoticeSlots, () => {
        const slots = noticeSlots.get(identity);
        if (!slots || slots.length === 0) return true;
        const winner = slots.reduce((best, entry) =>
            entry.priority > best.priority || (entry.priority === best.priority && entry.seq < best.seq) ? entry : best);
        return winner.id === id;
    }, () => true);
}

export function AiAvailabilityNotice({ availability, dedupePriority = 0, failFastQuota = false }: { availability: ReturnType<typeof useAiAvailability>; dedupePriority?: number; failFastQuota?: boolean }) {
    const t = useT();
    const locale = useLocale();
    const { status, checking, failed, refresh } = availability;
    const labels = {
        checking: 'brain.aiAvailability.checking', unknown: 'brain.aiAvailability.unknown',
        off: 'brain.aiAvailability.off', paused: 'brain.aiAvailability.paused',
        degraded: 'brain.aiAvailability.degraded', unverified: 'brain.aiAvailability.unverified',
    } as const;
    // Un estado ya conocido no se enmascara como «comprobando» al revalidar:
    // la pausa confirmada (motivo + renovación) sigue visible mientras se
    // relee, en vez de degradarse a una comprobación genérica que parecía
    // colgada. «Comprobando» solo se pinta sin ningún estado conocido.
    // Cerebro (failFastQuota): solo bloquea la pausa real sin ningún
    // candidato (can_start=false). En degradado hay respaldo activo
    // (Gemini con la cuota de OpenCode Go agotada): el envío sigue
    // habilitado y el aviso nombra al proveedor que responderá.
    const quotaResetAt = failFastQuota ? knownQuotaResetAt(status) : null;
    const quotaBlocked = failFastQuota && knownQuotaBlock(status);
    const key = quotaBlocked ? 'paused' : status?.state ?? (checking ? 'checking' : 'unknown');
    // Una sola línea clara (bug 13-dic-2026 01:49): el texto de estado ya
    // dice lo mismo que el motivo en degradado («se usará un respaldo… la
    // respuesta puede quedar incompleta») y en desactivada, así que ahí el
    // motivo no se repite. El motivo sigue existiendo para el título del
    // botón de envío del panel, donde va solo.
    const redundantReason = (key === 'degraded' && status?.reason === 'fallback')
        || (key === 'off' && status?.reason === 'disabled');
    const reasonKey = quotaBlocked ? 'brain.aiAvailability.reasonQuota'
        : status && !redundantReason ? aiAvailabilityReasonKey(status) : null;
    // La renovación de cuota (o la espera) va en la misma línea que el
    // estado, sin línea de «estado comprobado a las…»: ruido que no decide.
    const renewalCopy = !failed && (status?.state === 'paused' || status?.state === 'degraded') && status.resets_at
        ? aiResetsAtCopy(t, locale, status.resets_at) ?? (status.retry_after_seconds ? aiWaitCopy(t, status.retry_after_seconds) : null)
        : !failed && (status?.state === 'paused' || quotaBlocked) && status?.retry_after_seconds
            ? aiWaitCopy(t, status.retry_after_seconds)
            : null;
    // La identidad incluye la espera visible: dos pausas con el mismo motivo
    // pero distinta renovación/espera no son el mismo aviso y no se tapan.
    // Un bloqueo de cuota conocido es el mismo aviso aunque una superficie
    // lo diga en pausa (fail-fast: tesis/Cerebro) y otra en degradado con
    // respaldo (debate): misma renovación/espera = un solo aviso, y gana
    // la de mayor prioridad, que es la que dice la pausa con fecha.
    const providerLabel = status?.provider
        ? ({ gemini: 'Gemini', groq: 'Groq', 'opencode-go': 'OpenCode Go', 'opencode-go-subscription': 'OpenCode Go', 'opencode-free': 'OpenCode free', openrouter: 'OpenRouter' } as Record<string, string>)[status.provider] ?? status.provider
        : null;
    const stateCopy = key === 'degraded' && providerLabel
        ? t('brain.aiAvailability.degradedWithProvider', { provider: providerLabel })
        : t(labels[key]);
    const noticeIdentity = knownQuotaBlock(status)
        ? `quota|${status?.resets_at ?? ''}|${renewalCopy ?? ''}|${failed ? 'failed' : ''}`
        : `${key}|${reasonKey ?? ''}|${status?.resets_at ?? ''}|${renewalCopy ?? ''}|${failed ? 'failed' : ''}`;
    const noticeVisible = useNoticeSlot(noticeIdentity, dedupePriority);
    if (!noticeVisible) return null;
    return <div className="w-full rounded-md border border-gray-700 bg-surface-2 px-3 py-2.5 text-sm leading-6 text-gray-200">
        <div role="status" aria-live="polite" data-testid="ai-availability-state">
            <p className="flex items-start gap-2"><Info aria-hidden="true" className="mt-1 h-4 w-4 shrink-0 text-slate-400" /><span>{stateCopy}{reasonKey ? ` ${t(reasonKey)}` : null}{renewalCopy ? ` ${renewalCopy}` : null}</span></p>
            {failed && !checking && status ? <p>{t('brain.aiAvailability.refreshFailedBlocked')}</p> : null}
        </div>
        {failed && !checking ? <p>{t('brain.aiAvailability.checkFailedHint')}</p> : null}
        {/* Reintento solo cuando aplica: con la renovación a más de una
            hora, «Volver a comprobar» no cambia nada; la relectura
            automática al renovarse (y al reabrir) desbloquea sola. */}
        {quotaResetAt && !failed && new Date(quotaResetAt).getTime() - Date.now() > 3600_000 ? null : (
        <button type="button" disabled={checking} title={t('brain.aiAvailability.localOnly')} className="relative mt-1 inline-flex min-h-11 min-w-11 items-center underline underline-offset-2 before:absolute before:-inset-3 before:content-[''] disabled:opacity-50 sm:min-h-9" onClick={() => { void refresh(); }}>{t('brain.aiAvailability.refresh')}</button>
        )}
    </div>;
}
