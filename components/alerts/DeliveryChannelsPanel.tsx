'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { ChevronDown, ChevronUp, Sparkles } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import EmailNotifications from '@/components/alerts/EmailNotifications';
import PushNotifications from '@/components/alerts/PushNotifications';
import { Button } from '@/components/ui/button';
import { getEmailAlertStatus, setEmailAlertPreference } from '@/lib/actions/email-alerts.actions';
import { getPushStatus, setPushPreference } from '@/lib/actions/push.actions';
import {
    getTelegramSubscriptions,
    setTelegramSubscription,
    type TelegramSubscription,
} from '@/lib/actions/telegram.actions';
import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';
import type { PushEventType } from '@/lib/alerts/push-event-types';
import { PUSH_TYPE_LABEL_KEYS } from '@/lib/alerts/push-type-labels';
import { useT } from '@/lib/i18n/client';

const ESSENTIAL_TYPES: readonly PushEventType[] = ['price_alert', 'thesis_broken', 'daily_digest'];

export default function DeliveryChannelsPanel() {
    const ti = useT();
    const [expanded, setExpanded] = useState(true);
    const [refreshSignal, setRefreshSignal] = useState(0);
    const [presetBusy, setPresetBusy] = useState(false);
    const [telegramSubs, setTelegramSubs] = useState<TelegramSubscription[] | null>(null);
    const [telegramLoaded, setTelegramLoaded] = useState(false);
    const [telegramBusy, setTelegramBusy] = useState(false);
    const [telegramLoadError, setTelegramLoadError] = useState(false);
    const [telegramSaveError, setTelegramSaveError] = useState<PushEventType | null>(null);
    const [telegramReading, setTelegramReading] = useState(false);

    const loadTelegram = useCallback(async () => {
        // UNA GET compartida con correo y push (las tres lecturas en
        // paralelo en el servidor) en vez de una action de cliente por
        // canal: se ejecutaban EN SERIE (medido en prod, 7-dic-2026).
        try {
            const { telegramSubs: subs } = await fetchDeliveryChannels();
            if (Array.isArray(subs)) {
                setTelegramSubs(subs);
                setTelegramLoadError(false);
            } else {
                setTelegramLoadError(true);
            }
        } catch {
            setTelegramLoadError(true);
        } finally {
            setTelegramLoaded(true);
        }
    }, []);

    useEffect(() => {
        queueMicrotask(() => {
            void loadTelegram();
        });
    }, [loadTelegram]);

    async function retryTelegramLoad() {
        if (telegramReading || telegramBusy) return;
        setTelegramReading(true);
        try {
            await loadTelegram();
        } finally {
            setTelegramReading(false);
        }
    }

    const telegramChatId =
        telegramSubs?.find((item) => typeof item.chat_id === 'string' && item.chat_id.length > 0)
            ?.chat_id ?? null;

    async function toggleTelegram(eventType: PushEventType, enabled: boolean) {
        if (!telegramChatId || typeof setTelegramSubscription !== 'function') return;
        setTelegramBusy(true);
        try {
            const updated = await setTelegramSubscription(eventType, enabled, telegramChatId);
            setTelegramSaveError(current => current === eventType ? null : current);
            setTelegramSubs((prev) =>
                prev ? prev.map((item) => (item.event_type === eventType ? updated : item)) : prev,
            );
        } catch {
            setTelegramSaveError(eventType);
        } finally {
            setTelegramBusy(false);
        }
    }

    async function enableEssentials() {
        if (presetBusy) return;
        setPresetBusy(true);
        try {
            const [pushStatus, emailStatus, tgSubs] = await Promise.all([
                typeof getPushStatus === 'function' ? getPushStatus().catch(() => null) : null,
                typeof getEmailAlertStatus === 'function'
                    ? getEmailAlertStatus().catch(() => null)
                    : null,
                typeof getTelegramSubscriptions === 'function'
                    ? getTelegramSubscriptions().catch(() => null)
                    : null,
            ]);

            const chatId =
                tgSubs?.find((item) => typeof item.chat_id === 'string' && item.chat_id.length > 0)
                    ?.chat_id ?? telegramChatId;

            const tasks: Promise<unknown>[] = [];
            if (pushStatus?.enabled && pushStatus.devices > 0 && typeof setPushPreference === 'function') {
                for (const kind of ESSENTIAL_TYPES) {
                    tasks.push(setPushPreference(kind, true));
                }
            }
            if (emailStatus?.smtp && Boolean(emailStatus.email) && typeof setEmailAlertPreference === 'function') {
                for (const kind of ESSENTIAL_TYPES) {
                    tasks.push(setEmailAlertPreference(kind, true));
                }
            }
            if (chatId && typeof setTelegramSubscription === 'function') {
                for (const kind of ESSENTIAL_TYPES) {
                    tasks.push(setTelegramSubscription(kind, true, chatId));
                }
            }

            if (tasks.length === 0) {
                toast.info(ti('alerts.deliveryChannels.presetNoneReady'));
                return;
            }

            const settled = await Promise.allSettled(tasks);
            const anyFailed = settled.some((result) => result.status === 'rejected');
            setRefreshSignal((value) => value + 1);
            await loadTelegram();
            if (anyFailed) {
                toast.error(ti('alerts.deliveryChannels.presetError'));
            } else {
                toast.success(ti('alerts.deliveryChannels.presetDone'));
            }
        } finally {
            setPresetBusy(false);
        }
    }

    return (
        <section
            id="canales-entrega"
            aria-label={ti('alerts.deliveryChannels.title')}
            className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-4 sm:p-6 space-y-4"
        >
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h2 className="text-base font-semibold text-gray-100">
                        {ti('alerts.deliveryChannels.title')}
                    </h2>
                    <p className="mt-0.5 text-sm text-gray-400">
                        {ti('alerts.deliveryChannels.subtitle')}
                    </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-xs text-gray-300">
                        {ti('alerts.deliveryLabels.channel.telegram')}:{' '}
                        {telegramReading || !telegramLoaded
                            ? ti('alerts.deliveryChannels.telegramReading')
                            : telegramLoadError
                              ? ti('alerts.deliveryChannels.statusError')
                              : telegramChatId
                                ? ti('alerts.deliveryChannels.statusReady')
                                : ti('alerts.deliveryChannels.statusOff')}
                    </span>
                    <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        aria-expanded={expanded}
                        onClick={() => setExpanded((value) => !value)}
                        className="min-h-[44px] min-w-[44px] text-gray-300"
                    >
                        {expanded ? (
                            <ChevronUp aria-hidden="true" className="h-4 w-4" />
                        ) : (
                            <ChevronDown aria-hidden="true" className="h-4 w-4" />
                        )}
                    </Button>
                </div>
            </div>

            {expanded ? (
                <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-teal-800/40 bg-surface-2 p-3">
                        {/* Vivo A12: «Activar esenciales» habilitado mientras
                            todo estaba en error es un riesgo real (activa algo
                            sin saber por que canal llegara). Sin Telegram
                            leido no se puede saber que canales existen. */}
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => void enableEssentials()}
                            disabled={presetBusy || !telegramLoaded || telegramLoadError}
                            aria-busy={presetBusy}
                            className="h-auto min-h-[44px] max-w-full gap-2 whitespace-normal border-teal-700/70 py-2 text-left text-teal-200 hover:text-teal-100"
                        >
                            <Sparkles aria-hidden="true" className="h-4 w-4" />
                            {presetBusy
                                ? ti('alerts.deliveryChannels.presetApplying')
                                : ti('alerts.deliveryChannels.presetButton')}
                        </Button>
                        {(!telegramLoaded || telegramLoadError) && !presetBusy ? (
                            <p className="text-xs text-gray-500">{ti('alerts.deliveryChannels.presetNeedsChannels')}</p>
                        ) : null}
                    </div>

                    <div className="grid gap-4 lg:grid-cols-3">
                        <PushNotifications refreshSignal={refreshSignal} />

                        <EmailNotifications refreshSignal={refreshSignal} />

                        <section
                            data-testid="telegram-notifications"
                            id="alertas-telegram"
                            className="rounded-lg border border-gray-700/60 bg-surface-1 p-4 space-y-3"
                        >
                            <h2 className="text-lg font-semibold text-white">
                                {ti('alerts.deliveryChannels.telegramTitle')}
                            </h2>
                            {!telegramLoaded ? (
                                <p role="status" className="h-5 text-sm text-gray-400" data-testid="telegram-loading-space">{ti('alerts.deliveryChannels.telegramReading')}</p>
                            ) : telegramChatId && telegramSubs ? (
                                <>
                                    <p className="text-sm text-gray-400">
                                        {ti('alerts.deliveryChannels.telegramLinked')}
                                    </p>
                                    <fieldset className="space-y-2" disabled={telegramBusy || telegramReading || presetBusy}>
                                        <legend className="sr-only">
                                            {ti('alerts.deliveryChannels.telegramLegend')}
                                        </legend>
                                        {telegramSubs.map((sub) => {
                                            const key = sub.event_type as PushEventType;
                                            const labelKey = PUSH_TYPE_LABEL_KEYS[key];
                                            return (
                                                <label
                                                    key={sub.event_type}
                                                    className="flex min-h-11 items-center gap-3 text-sm text-gray-200"
                                                >
                                                    <input
                                                        type="checkbox"
                                                        className="size-5 shrink-0"
                                                        checked={sub.enabled}
                                                        onChange={(event) =>
                                                            void toggleTelegram(key, event.target.checked)
                                                        }
                                                    />
                                                    {labelKey ? ti(labelKey) : sub.event_type}
                                                </label>
                                            );
                                        })}
                                    </fieldset>
                                </>
                            ) : telegramLoadError ? null : (
                                <div className="space-y-2">
                                    <p className="text-sm text-gray-400">
                                        {ti('alerts.deliveryChannels.telegramNotLinked')}
                                    </p>
                                    <Link
                                        href="/settings/conexiones"
                                        className="inline-flex min-h-[44px] items-center text-sm text-teal-300 hover:underline"
                                    >
                                        {ti('alerts.deliveryChannels.telegramConnectLink')}
                                    </Link>
                                </div>
                            )}
                            {telegramLoadError ? <p role="alert" className="text-sm text-red-300">{ti('alerts.deliveryChannels.telegramErrorLoad')}</p> : null}
                            {telegramSaveError ? <p role="alert" className="text-sm text-red-300">{ti('alerts.deliveryChannels.telegramErrorSave')} {ti('alerts.deliveryChannels.telegramSaveNotRetried')}</p> : null}
                            {telegramLoadError || telegramSaveError ? (
                                <Button type="button" variant="outline" className="h-auto min-h-11 min-w-0 max-w-full whitespace-normal wrap-anywhere py-2 text-left" onClick={() => void retryTelegramLoad()} disabled={telegramBusy || telegramReading || presetBusy} aria-busy={telegramReading}>
                                    {telegramReading ? ti('alerts.deliveryChannels.telegramReading') : ti('alerts.deliveryChannels.telegramRetryLoad')}
                                </Button>
                            ) : null}
                        </section>
                    </div>
                </div>
            ) : null}
        </section>
    );
}
