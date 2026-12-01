'use client';

import { useEffect, useState } from 'react';
import {
    confirmTelegramLink,
    getTelegramLinkStatus,
    getTelegramStatus,
    startTelegramLink,
    type TelegramLinkStart,
    type TelegramStatus,
} from '@/lib/actions/telegram.actions';
import { useFormat, useT } from '@/lib/i18n/client';

/** El reto caduca a los 10 minutos; sondeamos cada 3 s mientras espera. */
const POLL_MS = 3_000;
const MAX_WAIT_MS = 10 * 60 * 1_000;

type Phase = 'idle' | 'waiting' | 'ready' | 'confirmed' | 'expired';

export default function TelegramLinkPanel() {
    const t = useT();
    const fmt = useFormat();
    const [status, setStatus] = useState<TelegramStatus | null>(null);
    const [statusError, setStatusError] = useState(false);
    const [reloadToken, setReloadToken] = useState(0);
    const [link, setLink] = useState<TelegramLinkStart | null>(null);
    const [chatId, setChatId] = useState<string | null>(null);
    const [phase, setPhase] = useState<Phase>('idle');
    const [starting, setStarting] = useState(false);
    const [confirming, setConfirming] = useState(false);
    const [copied, setCopied] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [pollError, setPollError] = useState<string | null>(null);

    useEffect(() => {
        let cancelled = false;
        getTelegramStatus()
            .then((value) => { if (!cancelled) setStatus(value); })
            .catch(() => { if (!cancelled) setStatusError(true); });
        return () => { cancelled = true; };
    }, [reloadToken]);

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
    const telegramUrl = botUsername ? `https://t.me/${encodeURIComponent(botUsername)}` : 'https://t.me/';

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
        const result = await startTelegramLink();
        setStarting(false);
        if (!result.ok) {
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
        const result = await confirmTelegramLink(link.challenge_id, chatId);
        setConfirming(false);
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
    }

    if (!status && !statusError) {
        return <p className="text-sm text-gray-400">{t('settings.telegram.loading')}</p>;
    }
    if (statusError || !status) {
        return (
            <div className="space-y-3">
                <p className="text-sm text-amber-300" role="alert">{t('settings.telegram.statusError')}</p>
                <button
                    className="min-h-11 rounded border border-teal-600 px-4 text-sm text-teal-300"
                    onClick={retryStatus}
                    type="button"
                >
                    {t('settings.telegram.retry')}
                </button>
            </div>
        );
    }

    return (
        <section aria-label={t('settings.telegram.panelAria')} className="space-y-4">
            <p className="text-sm text-gray-300">{t('settings.telegram.intro')}</p>
            {!status.configured ? (
                <p className="rounded-lg border border-amber-800/50 bg-amber-950/20 p-3 text-sm text-amber-200">
                    {t('settings.telegram.serverOff')}
                </p>
            ) : null}

            {phase === 'idle' || phase === 'expired' ? (
                <div className="space-y-3">
                    {phase === 'expired' ? (
                        <p className="text-sm text-amber-300" role="status">{t('settings.telegram.expired')}</p>
                    ) : null}
                    <button
                        aria-busy={starting}
                        className="min-h-11 rounded border border-teal-600 px-4 text-sm text-teal-300 disabled:opacity-50"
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
                <div className="space-y-3 rounded-lg border border-gray-700/60 bg-gray-900/40 p-3">
                    <div>
                        <p className="text-xs font-medium uppercase tracking-wide text-gray-400">
                            {t('settings.telegram.commandTitle')}
                        </p>
                        <code className="mt-1 block break-all rounded bg-gray-950 px-3 py-2 text-sm text-gray-100">
                            {link.command}
                        </code>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        <button
                            className="min-h-11 rounded border border-gray-600 px-4 text-sm text-gray-200"
                            onClick={() => void copyCommand()}
                            type="button"
                        >
                            {copied ? t('settings.telegram.copied') : t('settings.telegram.copy')}
                        </button>
                        <a
                            className="inline-flex min-h-11 items-center rounded border border-gray-600 px-4 text-sm text-teal-300 hover:underline"
                            href={telegramUrl}
                            rel="noopener noreferrer"
                            target="_blank"
                        >
                            {t('settings.telegram.openTelegram')}
                        </a>
                    </div>
                    <p className="text-xs text-gray-400">
                        {t('settings.telegram.expiresAt', {
                            time: fmt.formatUserDateTime(link.expires_at, { hour: '2-digit', minute: '2-digit' }),
                        })}
                    </p>
                    {!botUsername ? (
                        <p className="text-xs text-gray-400">{t('settings.telegram.botUnset')}</p>
                    ) : null}
                    {phase === 'waiting' ? (
                        <p className="text-sm text-gray-300" role="status">{t('settings.telegram.waiting')}</p>
                    ) : (
                        <div className="space-y-2">
                            <p className="text-sm text-gray-300" role="status">{t('settings.telegram.found')}</p>
                            <button
                                aria-busy={confirming}
                                className="min-h-11 rounded border border-teal-600 px-4 text-sm text-teal-300 disabled:opacity-50"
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
                <p className="rounded-lg border border-teal-800/50 bg-teal-950/30 p-3 text-sm text-teal-200" role="status">
                    {status.configured
                        ? t('settings.telegram.confirmed')
                        : t('settings.telegram.confirmedServerOff')}
                </p>
            ) : null}

            {pollError ? <p className="text-sm text-amber-300" role="alert">{pollError}</p> : null}
            {error ? <p className="text-sm text-amber-300" role="alert">{error}</p> : null}
        </section>
    );
}
