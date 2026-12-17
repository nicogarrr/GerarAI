'use client';

import { useEffect, useRef, useState } from 'react';
import {
    confirmTelegramLink,
    getTelegramLinkStatus,
    getTelegramSubscriptions,
    setTelegramSubscription,
    getTelegramPreferences,
    setTelegramPreferences,
    unlinkTelegram,
    startTelegramLink,
    type TelegramLinkStart,
    type TelegramStatus,
    type TelegramSubscription,
} from '@/lib/actions/telegram.actions';
import { fetchTelegramPanel } from '@/lib/settings/telegram-panel-fetch';
import type { PushEventType } from '@/lib/alerts/push-event-types';
import { PUSH_TYPE_LABEL_KEYS } from '@/lib/alerts/push-type-labels';
import { ownKey } from '@/lib/i18n/own-key';
import { useFormat, useT } from '@/lib/i18n/client';

/** El reto caduca a los 10 minutos; sondeamos cada 3 s mientras espera. */
const POLL_MS = 3_000;
const MAX_WAIT_MS = 10 * 60 * 1_000;
/**
 * «Comprobando…» no puede quedarse para siempre:
 * si el servidor no responde, a los 15 s se muestra el error con reintento.
 * Si la respuesta llega después, se pinta el estado real igualmente.
 */
const STATUS_TIMEOUT_MS = 15_000;
/**
 * Conectar/confirmar tampoco pueden quedarse en «Conectando…» para siempre
 * (A14 H6, sigue en A15): si la acción no responde en 30 s se declara el
 * error y el botón vuelve. La acción perdedora no toca el estado.
 */
const ACTION_TIMEOUT_MS = 30_000;

function withActionTimeout<T>(promise: Promise<T>): Promise<T | null> {
    return Promise.race([
        promise,
        new Promise<null>((resolve) => { setTimeout(() => resolve(null), ACTION_TIMEOUT_MS); }),
    ]);
}

type Phase = 'idle' | 'waiting' | 'ready' | 'confirmed' | 'expired';

function optionalAction<T>(getter: () => T): T | undefined {
    try {
        const fn = getter();
        return typeof fn === 'function' ? fn : undefined;
    } catch {
        return undefined;
    }
}

export default function TelegramLinkPanel() {
    const t = useT();
    const fmt = useFormat();
    const [status, setStatus] = useState<TelegramStatus | null>(null);
    const [statusError, setStatusError] = useState(false);
    const [reloadToken, setReloadToken] = useState(0);
    const region = useRef<HTMLElement>(null);
    const retry = useRef<HTMLButtonElement>(null);
    const [link, setLink] = useState<TelegramLinkStart | null>(null);
    const [chatId, setChatId] = useState<string | null>(null);
    const [phase, setPhase] = useState<Phase>('idle');
    const [starting, setStarting] = useState(false);
    const [confirming, setConfirming] = useState(false);
    const [copied, setCopied] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [pollError, setPollError] = useState<string | null>(null);
    const [subscriptions, setSubscriptions] = useState<TelegramSubscription[] | null>(null);
    const [subsError, setSubsError] = useState<string | null>(null);
    const [togglingType, setTogglingType] = useState<string | null>(null);
    const [quietStart, setQuietStart] = useState('');
    const [quietEnd, setQuietEnd] = useState('');
    const [maxPerHour, setMaxPerHour] = useState(20);
    const [prefsMsg, setPrefsMsg] = useState<string | null>(null);
    const [unlinking, setUnlinking] = useState(false);

    useEffect(() => {
        if (phase !== 'confirmed') return;
        let cancelled = false;
        getTelegramPreferences()
            .then((prefs) => {
                if (cancelled) return;
                setQuietStart(prefs.quiet_start ?? '');
                setQuietEnd(prefs.quiet_end ?? '');
                setMaxPerHour(prefs.max_per_hour);
            })
            .catch(() => { if (!cancelled) setPrefsMsg(t('settings.telegram.quietError')); });
        return () => { cancelled = true; };
    }, [phase, t]);

    async function savePreferences() {
        setPrefsMsg(null);
        try {
            await setTelegramPreferences({
                quiet_start: quietStart || null,
                quiet_end: quietEnd || null,
                timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Madrid',
                max_per_hour: maxPerHour,
            });
            setPrefsMsg(t('settings.telegram.quietSaved'));
        } catch {
            setPrefsMsg(t('settings.telegram.quietError'));
        }
    }

    async function unlink() {
        setUnlinking(true);
        setError(null);
        try {
            await unlinkTelegram();
            setChatId(null);
            setLink(null);
            setSubsError(null);
            setSubscriptions((prev) => prev?.map((item) => ({ ...item, enabled: false, chat_id: null })) ?? prev);
            setPhase('idle');
        } catch {
            setError(t('settings.telegram.unlinkError'));
        } finally {
            setUnlinking(false);
        }
    }

    useEffect(() => {
        let cancelled = false;
        const timer = setTimeout(() => { if (!cancelled) setStatusError(true); }, STATUS_TIMEOUT_MS);
        // UNA GET (estado + suscripciones en paralelo en el servidor) en vez
        // de las dos actions de cliente, que se ejecutaban EN SERIE (medido
        // en prod, 7-dic-2026). Misma degradación: fetch rechazado = error
        // visible con reintento; suscripciones null = se omiten.
        fetchTelegramPanel()
            .then(({ status: value, subscriptions: subs }) => {
                if (cancelled) return;
                clearTimeout(timer);
                setStatusError(false);
                setStatus(value);
                if (!Array.isArray(subs)) {
                    // Sin suscripciones no se pierde el enlace: si el estado
                    // dice que hay chat, se pinta confirmado y Desvincular /
                    // Cambiar chat siguen a mano (antes vivian dentro del
                    // bloque de suscripciones y desaparecian con el fallo).
                    setSubsError(t('settings.telegram.subscriptionsLoadError'));
                    if (value.has_chat_id) {
                        setPhase((prev) => (prev === 'waiting' || prev === 'ready' ? prev : 'confirmed'));
                    }
                }
                if (Array.isArray(subs)) {
                    setSubscriptions(subs);
                    const linkedChat =
                        subs.find((item) => typeof item.chat_id === 'string' && item.chat_id.length > 0)?.chat_id ??
                        null;
                    if (linkedChat) {
                        setChatId(linkedChat);
                        setPhase((prev) => (prev === 'waiting' || prev === 'ready' ? prev : 'confirmed'));
                    }
                }
            })
            .catch(() => { if (!cancelled) { clearTimeout(timer); setStatusError(true); } });
        return () => { cancelled = true; clearTimeout(timer); };
    }, [reloadToken, t]);

    useEffect(() => {
        if (phase !== 'waiting' || !link) return;
        let cancelled = false;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const parsed = Date.parse(link.expires_at);
        const deadline = Number.isFinite(parsed)
            ? Math.min(parsed, Date.now() + MAX_WAIT_MS)
            : Date.now() + MAX_WAIT_MS;
        const poll = async () => {
            if (cancelled) return;
            if (Date.now() >= deadline) {
                setPollError(null);
                setPhase('expired');
                return;
            }
            try {
                const current = await getTelegramLinkStatus(link.challenge_id);
                if (cancelled) return;
                setPollError(null);
                if (current.chat_id) {
                    setChatId(current.chat_id);
                    setPhase(current.confirmed ? 'confirmed' : 'ready');
                    return;
                }
            } catch {
                if (!cancelled) setPollError(t('settings.telegram.pollError'));
            }
            if (cancelled) return;
            if (Date.now() >= deadline) {
                setPollError(null);
                setPhase('expired');
                return;
            }
            timer = setTimeout(poll, POLL_MS);
        };
        void poll();
        return () => {
            cancelled = true;
            if (timer) clearTimeout(timer);
        };
    }, [link, phase, t]);

    const botUsername = status?.bot_username?.trim().replace(/^@/, '') ?? '';
    // Sin nombre de bot no hay enlace que pintar: `https://t.me/` a secas
    // no lleva a ningún bot. Se muestra «bot no configurado» con reintento.
    const telegramUrl = botUsername ? `https://t.me/${encodeURIComponent(botUsername)}` : null;

    function retryStatus() {
        setStatus(null);
        setStatusError(false);
        setReloadToken((value) => value + 1);
    }

    async function start() {
        setStarting(true);
        setCopied(false);
        setError(null);
        setPollError(null);
        let result: Awaited<ReturnType<typeof startTelegramLink>> | null;
        try {
            result = await withActionTimeout(startTelegramLink());
        } catch {
            result = null;
        } finally {
            setStarting(false);
        }
        if (!result?.ok) {
            setError(t('settings.telegram.startError'));
            return;
        }
        setLink(result.link);
        setChatId(null);
        setPhase('waiting');
    }

    async function copyCommand() {
        if (!link) return;
        try {
            await navigator.clipboard.writeText(link.command);
            setCopied(true);
            setError(null);
        } catch {
            setError(t('settings.telegram.copyFailed'));
        }
    }

    async function confirm() {
        if (!link || !chatId) return;
        setConfirming(true);
        setError(null);
        let result: Awaited<ReturnType<typeof confirmTelegramLink>> | null;
        try {
            result = await withActionTimeout(confirmTelegramLink(link.challenge_id, chatId));
        } catch {
            result = null;
        } finally {
            setConfirming(false);
        }
        if (!result) {
            setError(t('settings.telegram.confirmError'));
            return;
        }
        if (!result.ok) {
            if (result.reason === 'expired') {
                setPollError(null);
                setPhase('expired');
            } else if (result.reason === 'mismatch') {
                setLink(null);
                setChatId(null);
                setPhase('idle');
                setError(t('settings.telegram.confirmMismatch'));
            } else {
                setError(t('settings.telegram.confirmError'));
            }
            return;
        }
        setPollError(null);
        setPhase('confirmed');
        const subsFn = optionalAction(() => getTelegramSubscriptions);
        if (subsFn) {
            subsFn()
                .then((subs) => {
                    if (Array.isArray(subs)) setSubscriptions(subs);
                })
                .catch(() => {
                    setSubsError(t('settings.telegram.subscriptionsLoadError'));
                });
        }
    }

    async function toggleSubscription(eventType: PushEventType, enabled: boolean) {
        const setFn = optionalAction(() => setTelegramSubscription);
        if (!chatId || !setFn) return;
        setTogglingType(eventType);
        setSubsError(null);
        try {
            const updated = await setFn(eventType, enabled, chatId);
            setSubscriptions((prev) =>
                prev ? prev.map((item) => (item.event_type === eventType ? updated : item)) : prev,
            );
        } catch {
            setSubsError(t('settings.telegram.subscriptionsSaveError'));
        } finally {
            setTogglingType(null);
        }
    }

    useEffect(() => {
        // Si el usuario se movió a otra sección durante la espera, no recuperar su foco.
        if (statusError && reloadToken > 0 && document.activeElement === region.current) retry.current?.focus();
    }, [statusError, reloadToken]);

    // El mismo nodo sobrevive a error → espera → respuesta, aunque el botón desaparezca.
    const regionProps = { ref: region, tabIndex: -1, 'aria-label': t('settings.telegram.panelAria') };
    if (!status && !statusError) {
        return (
            <section {...regionProps}>
                <p className="text-base text-ink-secondary" role="status">{t('settings.telegram.loading')}</p>
            </section>
        );
    }
    if (statusError || !status) {
        return (
            <section {...regionProps} className="space-y-3">
                <p className="text-base text-ink-secondary" role="alert">{t('settings.telegram.statusError')}</p>
                <button
                    ref={retry}
                    className="min-h-11 rounded border border-accent-border-strong px-4 text-base text-accent-ink"
                    onClick={() => {
                        region.current?.focus({ preventScroll: true });
                        retryStatus();
                    }}
                    type="button"
                >
                    {t('settings.telegram.retry')}
                </button>
            </section>
        );
    }

    return (
        <section {...regionProps} className="space-y-4">
            {phase === 'confirmed' ? null : <p className="text-base text-chrome-ink">{t('settings.telegram.intro')}</p>}
            {phase === 'idle' || phase === 'expired' ? (
                <div className="space-y-3">
                    {phase === 'expired' ? (
                        <p className="text-base text-ink-secondary" role="status">{t('settings.telegram.expired')}</p>
                    ) : null}
                    <button
                        aria-busy={starting}
                        className="min-h-11 rounded border border-accent-border-strong px-4 text-base text-accent-ink disabled:opacity-50"
                        disabled={starting}
                        onClick={() => void start()}
                        type="button"
                    >
                        {starting
                            ? t('settings.telegram.starting')
                            : phase === 'expired'
                                ? t('settings.telegram.regenerate')
                                : t('settings.telegram.connect')}
                    </button>
                </div>
            ) : null}

            {link && (phase === 'waiting' || phase === 'ready') ? (
                <div className="space-y-3 rounded-lg border border-theme-separator/60 bg-surface-0/40 p-3">
                    <div>
                        <p className="text-base font-medium uppercase tracking-wide text-ink-secondary">
                            {t('settings.telegram.commandTitle')}
                        </p>
                        <code className="mt-1 block break-all rounded bg-recessed-surface px-3 py-2 text-base text-ink-heading">
                            {link.command}
                        </code>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        <button
                            className="min-h-11 rounded border border-chrome-search-border px-4 text-base text-ink-emphasis"
                            onClick={() => void copyCommand()}
                            type="button"
                        >
                            {copied ? t('settings.telegram.copied') : t('settings.telegram.copy')}
                        </button>
                        {telegramUrl ? (
                            <a
                                className="inline-flex min-h-11 items-center rounded border border-chrome-search-border px-4 text-base text-accent-ink hover:underline"
                                href={telegramUrl}
                                rel="noopener noreferrer"
                                target="_blank"
                            >
                                {t('settings.telegram.openTelegram')}
                            </a>
                        ) : (
                            <span className="inline-flex min-h-11 flex-col justify-center gap-1">
                                <button
                                    className="min-h-11 self-start rounded border border-chrome-search-border px-4 text-base text-accent-ink"
                                    onClick={retryStatus}
                                    type="button"
                                >
                                    {t('settings.telegram.retry')}
                                </button>
                            </span>
                        )}
                    </div>
                    <p className="text-base text-ink-secondary">
                        {t('settings.telegram.expiresAt', {
                            time: fmt.formatUserDateTime(link.expires_at, { hour: '2-digit', minute: '2-digit' }),
                        })}
                    </p>
                    {phase === 'waiting' ? (
                        <p className="text-base text-chrome-ink" role="status">{t('settings.telegram.waiting')}</p>
                    ) : (
                        <div className="space-y-2">
                            <p className="text-base text-chrome-ink" role="status">{t('settings.telegram.found')}</p>
                            <button
                                aria-busy={confirming}
                                className="min-h-11 rounded border border-accent-border-strong px-4 text-base text-accent-ink disabled:opacity-50"
                                disabled={confirming}
                                onClick={() => void confirm()}
                                type="button"
                            >
                                {confirming ? t('settings.telegram.confirming') : t('settings.telegram.confirm')}
                            </button>
                        </div>
                    )}
                </div>
            ) : null}

            {phase === 'confirmed' ? (
                <div className="space-y-4">
                    <p className="rounded-lg border border-teal-800/50 appearance-light:border-accent-border bg-teal-950/30 appearance-light:bg-accent p-3 text-base text-chrome-level" role="status">
                        {t('settings.telegram.confirmed')}
                    </p>
                    {subscriptions ? (
                        <div className="space-y-3 rounded-lg border border-theme-separator/60 bg-surface-2 p-4">
                            <h3 className="text-base font-semibold text-ink-emphasis">
                                {t('settings.telegram.subscriptionsTitle')}
                            </h3>
                            <fieldset className="space-y-1.5" disabled={togglingType !== null}>
                                <legend className="sr-only">{t('settings.telegram.subscriptionsLegend')}</legend>
                                {subscriptions.map((sub) => {
                                    const key = sub.event_type as PushEventType;
                                    const labelKey = ownKey(PUSH_TYPE_LABEL_KEYS, key);
                                    return (
                                        <label
                                            key={sub.event_type}
                                            className="flex min-h-11 items-center gap-3 text-base text-ink-emphasis"
                                        >
                                            <input
                                                type="checkbox"
                                                className="size-5 shrink-0"
                                                checked={sub.enabled}
                                                onChange={(event) =>
                                                    void toggleSubscription(key, event.target.checked)
                                                }
                                            />
                                            {labelKey ? t(labelKey) : sub.event_type}
                                        </label>
                                    );
                                })}
                            </fieldset>
                            <div className="space-y-2 border-t border-theme-separator/60 pt-3">
                                <h4 className="text-base font-semibold text-ink-emphasis">{t('settings.telegram.quietTitle')}</h4>
                                <div className="flex flex-wrap items-end gap-3">
                                    <label className="text-base text-chrome-ink">
                                        {t('settings.telegram.quietStart')}
                                        <input type="time" value={quietStart} onChange={(e) => setQuietStart(e.target.value)} className="mt-1 block min-h-11 rounded border border-chrome-search-border bg-transparent px-2 text-base" />
                                    </label>
                                    <label className="text-base text-chrome-ink">
                                        {t('settings.telegram.quietEnd')}
                                        <input type="time" value={quietEnd} onChange={(e) => setQuietEnd(e.target.value)} className="mt-1 block min-h-11 rounded border border-chrome-search-border bg-transparent px-2 text-base" />
                                    </label>
                                    <label className="text-base text-chrome-ink">
                                        {t('settings.telegram.maxPerHour')}
                                        <input type="number" min={1} max={200} value={maxPerHour} onChange={(e) => setMaxPerHour(Number(e.target.value))} className="mt-1 block min-h-11 w-24 rounded border border-chrome-search-border bg-transparent px-2 text-base" />
                                    </label>
                                    <button type="button" onClick={() => void savePreferences()} className="min-h-11 rounded border border-accent-border-strong px-3 text-base text-accent-ink">
                                        {t('settings.telegram.quietSave')}
                                    </button>
                                </div>
                                {!quietStart && !quietEnd ? <p className="text-base text-ink-secondary">{t('settings.telegram.quietOff')}</p> : null}
                                {prefsMsg ? <p className="text-base text-chrome-ink" role="status">{prefsMsg}</p> : null}
                            </div>
                        </div>
                    ) : null}
                    {subsError ? (
                        <div className="space-y-2">
                            <p className="text-base text-chrome-ink" role="alert">{subsError}</p>
                            <button
                                type="button"
                                className="min-h-11 rounded border border-accent-border-strong px-4 text-base text-accent-ink"
                                onClick={retryStatus}
                            >
                                {t('settings.telegram.retry')}
                            </button>
                        </div>
                    ) : null}
                    {/* Fuera del bloque de suscripciones: si estas fallan al
                        cargar, desvincular o cambiar de chat no desaparece. */}
                    <div className="flex flex-wrap gap-2">
                        <button
                            aria-busy={starting}
                            className="min-h-11 rounded border border-chrome-search-border px-3 text-base text-chrome-ink hover:text-ink-maximum disabled:opacity-50"
                            disabled={starting}
                            onClick={() => void start()}
                            type="button"
                        >
                            {starting ? t('settings.telegram.starting') : t('settings.telegram.reconnect')}
                        </button>
                        <button type="button" disabled={unlinking} onClick={() => void unlink()} className="min-h-11 rounded border border-red-800 appearance-light:border-destructive px-3 text-base text-feedback-error-ink disabled:opacity-50">
                            {unlinking ? t('settings.telegram.unlinking') : t('settings.telegram.unlink')}
                        </button>
                    </div>
                </div>
            ) : null}

            {pollError ? <p className="text-base text-ink-secondary" role="alert">{pollError}</p> : null}
            {error ? <p className="text-base text-ink-secondary" role="alert">{error}</p> : null}
        </section>
    );
}
