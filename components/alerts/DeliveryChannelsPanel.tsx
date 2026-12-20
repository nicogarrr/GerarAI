'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { ChevronDown, ChevronUp, Sparkles } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import EmailNotifications from '@/components/alerts/EmailNotifications';
import PushNotifications from '@/components/alerts/PushNotifications';
import { Button } from '@/components/ui/button';
import { InfoTip } from '@/components/ui/info-tip';
import { setEmailAlertPreference } from '@/lib/actions/email-alerts.actions';
import { setPushPreference } from '@/lib/actions/push.actions';
import { sendDeliveryTest, type DeliveryTestChannel, type DeliveryTestResult } from '@/lib/actions/delivery-test.actions';
import {
    setTelegramSubscription,
    type TelegramSubscription,
} from '@/lib/actions/telegram.actions';
import { fetchDeliveryChannels, type DeliveryChannelsData } from '@/lib/alerts/delivery-channels-fetch';
import { deliveryChannelsAllServerOff, instanceSetupSteps, privateTelegramChatId } from '@/lib/alerts/channel-status';
import type { PushEventType } from '@/lib/alerts/push-event-types';
import { PUSH_TYPE_LABEL_KEYS } from '@/lib/alerts/push-type-labels';
import { ownKey } from '@/lib/i18n/own-key';
import { useT } from '@/lib/i18n/client';

type TestedDelivery = DeliveryTestResult & { channel: DeliveryTestChannel };

const ESSENTIAL_TYPES: readonly PushEventType[] = ['price_alert', 'thesis_broken', 'daily_digest'];

function essentialsEnabled(preferences: { event_type: string; enabled: boolean }[] | null) {
    return ESSENTIAL_TYPES.every(type => preferences?.some(item => item.event_type === type && item.enabled));
}

/** Guías oficiales de cada canal (documentación del proveedor, no una
 *  ruta inventada): crear el bot, contraseña de aplicación para SMTP y
 *  Web Push/VAPID. Solo se enlazan desde Ajustes, dentro del desplegable
 *  de configuración de la instancia. */
const INSTANCE_SETUP_GUIDES: Record<'telegram' | 'email' | 'push', string> = {
    telegram: 'https://core.telegram.org/bots#how-do-i-create-a-bot',
    email: 'https://support.google.com/accounts/answer/185833',
    push: 'https://developer.mozilla.org/en-US/docs/Web/API/Push_API',
};

export default function DeliveryChannelsPanel() {
    const ti = useT();
    const [expanded, setExpanded] = useState(true);
    const [refreshSignal, setRefreshSignal] = useState(0);
    const [presetBusy, setPresetBusy] = useState(false);
    // undefined: leyendo; null: sin comprobar; objeto: una única lectura de ambos datos.
    const [telegram, setTelegram] = useState<{ configured: boolean; subs: TelegramSubscription[] } | null>();
    const telegramLoaded = telegram !== undefined;
    const telegramLoadError = telegram === null;
    const telegramConfigured = telegram?.configured;
    const telegramSubs = telegram?.subs ?? null;
    const [telegramBusy, setTelegramBusy] = useState(false);
    const [telegramSaveError, setTelegramSaveError] = useState<PushEventType | null>(null);
    const [telegramReading, setTelegramReading] = useState(false);
    const [channelsData, setChannelsData] = useState<DeliveryChannelsData | null>(null);
    const [testBusy, setTestBusy] = useState<DeliveryTestChannel | null>(null);
    const [testResult, setTestResult] = useState<TestedDelivery | null>(null);

    // Prueba de entrega real (1/hora y canal, al destino propio verificado):
    // el resultado se pinta tal cual responde el backend; sin configuración
    // o sin destino dice eso, nunca «enviado».
    async function runDeliveryTest(channel: DeliveryTestChannel) {
        setTestBusy(channel);
        setTestResult(null);
        try {
            const result = await sendDeliveryTest(channel);
            // No atribuir el éxito de otro canal a la prueba solicitada.
            if (result.channel !== channel) throw new Error('delivery test channel mismatch');
            setTestResult({ ...result, channel });
        } catch {
            setTestResult({ channel, status: 'failed', error: null });
        } finally {
            setTestBusy(null);
        }
    }

    function testResultText(result: TestedDelivery): string {
        const channelLabel = ti(`alerts.deliveryLabels.channel.${result.channel}` as const);
        if (result.status === 'delivered') return ti('alerts.deliveryChannels.testDelivered', { channel: channelLabel });
        if (result.status === 'not_configured') return ti('alerts.deliveryChannels.testNotConfigured', { channel: channelLabel });
        if (result.status === 'skipped') return ti('alerts.deliveryChannels.testSkipped', { channel: channelLabel });
        if (result.status === 'cooldown') return ti('alerts.deliveryChannels.testCooldown', { channel: channelLabel });
        return ti('alerts.deliveryChannels.testFailed', { channel: channelLabel });
    }

    const loadTelegram = useCallback(async (fresh = false) => {
        // UNA GET compartida con correo y push (las tres lecturas en
        // paralelo en el servidor) en vez de una action de cliente por
        // canal: se ejecutaban EN SERIE (medido en prod, 7-dic-2026).
        try {
            const data = await fetchDeliveryChannels({ fresh });
            if (!Array.isArray(data.telegramSubs) || typeof data.telegramConfigured !== 'boolean') {
                throw new Error('telegram status unavailable');
            }
            setTelegram({ configured: data.telegramConfigured, subs: data.telegramSubs });
            setChannelsData(data);
            return data;
        } catch {
            setTelegram(null);
            return null;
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

    const telegramChatId = privateTelegramChatId(telegramSubs);
    // Un paso claro: qué falta exactamente en cada canal para poder activar.
    // Sin ningún canal listo el preset se deshabilita con el motivo, en vez
    // de dejar pulsar y responder un genérico «conecta un canal».
    const blockers: string[] = [];
    let anyChannelReady = false;
    if (channelsData) {
        const { pushStatus, emailStatus } = channelsData;
        // «Sin comprobar» no es «apagado en el servidor»: un canal que no
        // se pudo leer dice eso una sola vez (antes push+correo sin dato
        // repetían el mismo motivo y Telegram desconocido se afirmaba
        // como no configurado). Listo = canal que entregaría el preset,
        // contado por canal y no por «menos de tres motivos».
        const unavailable = ti('alerts.form.channelsUnavailable');
        const addBlocker = (text: string) => {
            if (!blockers.includes(text)) blockers.push(text);
        };
        if (!pushStatus) addBlocker(unavailable);
        else if (!pushStatus.enabled || !pushStatus.public_key) { /* apagado en servidor: no se anuncia */ }
        else if (pushStatus.devices <= 0) addBlocker(`${ti('alerts.form.channelPushNoDevices')}: ${ti('alerts.push.enable')}`);
        else anyChannelReady = true;
        if (!emailStatus) addBlocker(unavailable);
        else if (!emailStatus.smtp) { /* apagado en servidor: no se anuncia */ }
        else if (!emailStatus.email) addBlocker(ti('alerts.email.noBinding'));
        else anyChannelReady = true;
        if (telegramConfigured === undefined) addBlocker(unavailable);
        else if (!telegramConfigured) { /* apagado en servidor: no se anuncia */ }
        else if (!telegramChatId) addBlocker(ti('alerts.deliveryChannels.telegramNotLinked'));
        else anyChannelReady = true;
    }
    // Los tres apagados por el SERVIDOR (decisión única en channel-status):
    // desde la cuenta no hay nada que activar; el siguiente paso es del
    // administrador de la instancia, no del usuario.
    const allServerOff = deliveryChannelsAllServerOff(telegramConfigured, channelsData);
    // Qué falta en el servidor, solo aquí en Ajustes y tras un desplegable
    // cerrado: accionable para quien administra la instancia sin convertir
    // cada canal apagado en una línea de ruido para el resto de cuentas.
    const setupSteps = instanceSetupSteps(telegramConfigured, channelsData);
    const instanceSetup = setupSteps.length > 0 ? (
        <details data-testid="channels-instance-setup" className="rounded-lg border border-gray-700/60 bg-surface-2/40 px-3 py-2">
            <summary className="flex min-h-[44px] cursor-pointer items-center text-sm font-medium text-gray-200">
                {ti('alerts.deliveryChannels.setupSummary')}
            </summary>
            <ul className="space-y-2 pb-2">
                {setupSteps.map((step) => (
                    <li key={step.channel} className="flex flex-wrap items-baseline gap-x-2 text-sm text-gray-300">
                        <span>
                            <span className="font-medium text-gray-100">{ti(`alerts.deliveryLabels.channel.${step.channel}` as const)}:</span>{' '}
                            {ti(step.missingKey)}
                        </span>
                        <a
                            href={INSTANCE_SETUP_GUIDES[step.channel]}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex min-h-[44px] items-center text-teal-300 hover:underline"
                        >
                            {ti('alerts.deliveryChannels.setupGuide')}
                        </a>
                    </li>
                ))}
            </ul>
            <p className="pb-2 text-sm text-gray-400">{ti('alerts.deliveryChannels.setupTestHint')}</p>
        </details>
    ) : null;
    const presetDisabled = presetBusy || !telegramLoaded || telegramLoadError || telegramReading || telegramBusy
        || (channelsData !== null && !anyChannelReady);
    // Canales que el servidor sí puede enviar: solo esos se enseñan
    // (chips, prueba de entrega y secciones). Sin ninguno, el panel deja
    // un estado final compacto (En la app + una línea) en vez de
    // desaparecer tras cargar o anunciar «no activado» tres veces.
    const testChannels: DeliveryTestChannel[] = [
        ...(telegramConfigured && telegramChatId ? ['telegram' as const] : []),
        ...(channelsData?.emailStatus?.smtp ? ['email' as const] : []),
        ...(channelsData?.pushStatus?.enabled && channelsData.pushStatus.public_key ? ['push' as const] : []),
    ];

    async function toggleTelegram(eventType: PushEventType, enabled: boolean) {
        if (!telegramChatId || (enabled && !telegramConfigured)) return;
        setTelegramBusy(true);
        try {
            const updated = await setTelegramSubscription(eventType, enabled, telegramChatId);
            setTelegramSaveError(current => current === eventType ? null : current);
            setTelegram(prev => prev && ({
                ...prev,
                subs: prev.subs.map(item => item.event_type === eventType ? updated : item),
            }));
        } catch {
            setTelegramSaveError(eventType);
        } finally {
            setTelegramBusy(false);
        }
    }

    async function enableEssentials() {
        if (presetDisabled) return;
        setPresetBusy(true);
        try {
            // Una sola GET nueva, sin recurrir al chat del montaje. Una
            // lectura incompleta no autoriza altas parciales por sorpresa.
            const current = await loadTelegram(true);
            if (!current?.pushStatus || !current.emailStatus) {
                toast.error(ti('alerts.deliveryChannels.presetError'));
                return;
            }
            const { pushStatus, emailStatus } = current;
            const chatId = current.telegramConfigured ? privateTelegramChatId(current.telegramSubs) : null;
            const email = emailStatus.smtp ? emailStatus.email : null;
            const push = pushStatus.enabled && pushStatus.public_key && pushStatus.devices > 0;

            const tasks: Promise<unknown>[] = [];
            if (push) {
                for (const kind of ESSENTIAL_TYPES) {
                    tasks.push(setPushPreference(kind, true));
                }
            }
            if (email) {
                for (const kind of ESSENTIAL_TYPES) {
                    tasks.push(setEmailAlertPreference(kind, true));
                }
            }
            if (chatId) {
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
            // Confirmar el opt-in guardado en cada destino que se intentó
            // activar. Ni un 2xx ni un chat distinto acreditan ese guardado.
            const saved = await loadTelegram(true);
            const confirmed = saved
                && (!chatId || (saved.telegramConfigured && privateTelegramChatId(saved.telegramSubs) === chatId
                    && essentialsEnabled(saved.telegramSubs)))
                && (!email || (saved.emailStatus?.smtp && saved.emailStatus.email === email
                    && essentialsEnabled(saved.emailStatus.preferences)))
                && (!push || (saved.pushStatus?.enabled && saved.pushStatus.devices > 0
                    && essentialsEnabled(saved.pushStatus.preferences)));
            if (anyFailed || !confirmed) {
                toast.error(ti('alerts.deliveryChannels.presetError'));
            } else {
                toast.success(ti('alerts.deliveryChannels.presetDone'));
            }
        } finally {
            setPresetBusy(false);
        }
    }

    const hasWithdrawable = Boolean(telegramChatId)
        || channelsData?.emailStatus?.preferences.some((pref) => pref.enabled)
        || channelsData?.pushStatus?.preferences.some((pref) => pref.enabled);
    if (allServerOff && !hasWithdrawable) {
        return (
            <section
                id="canales-entrega"
                aria-label={ti('alerts.deliveryChannels.title')}
                className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-3 sm:p-4 space-y-2"
            >
                <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-semibold text-gray-100">
                        {ti('alerts.deliveryChannels.title')}
                    </h2>
                    <InfoTip label={ti('alerts.deliveryChannels.title')}>{ti('alerts.deliveryChannels.info')}</InfoTip>
                    <span className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-sm text-gray-300">
                        {ti('alerts.deliveryLabels.channel.inApp')}: {ti('alerts.deliveryChannels.statusReady')}
                    </span>
                </div>
                <p role="status" className="text-sm text-gray-300">{ti('alerts.deliveryChannels.inAppOnly')}</p>
                {instanceSetup}
            </section>
        );
    }

    return (
        <section
            id="canales-entrega"
            aria-label={ti('alerts.deliveryChannels.title')}
            className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-3 sm:p-4 space-y-3"
        >
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                    <h2 className="text-base font-semibold text-gray-100">
                        {ti('alerts.deliveryChannels.title')}
                    </h2>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {telegramConfigured === false ? null : (
                    <span className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-sm text-gray-300">
                        {ti('alerts.deliveryLabels.channel.telegram')}:{' '}
                        {telegramReading || !telegramLoaded
                            ? ti('alerts.deliveryChannels.telegramReading')
                            : telegramLoadError
                              ? ti('alerts.deliveryChannels.statusError')
                              : telegramChatId
                                ? ti('alerts.deliveryChannels.statusReady')
                                : ti('alerts.deliveryChannels.statusOff')}
                    </span>
                    )}
                    {channelsData ? ([
                        {
                            label: ti('alerts.deliveryLabels.channel.email'),
                            status: !channelsData.emailStatus
                                ? ti('alerts.deliveryChannels.statusError')
                                : !channelsData.emailStatus.smtp
                                  ? null
                                  : !channelsData.emailStatus.email
                                    ? ti('alerts.deliveryChannels.statusNoEmail')
                                    : ti('alerts.deliveryChannels.statusReady'),
                        },
                        {
                            label: ti('alerts.deliveryLabels.channel.push'),
                            status: !channelsData.pushStatus
                                ? ti('alerts.deliveryChannels.statusError')
                                : !channelsData.pushStatus.enabled || !channelsData.pushStatus.public_key
                                  ? null
                                  : channelsData.pushStatus.devices <= 0
                                    ? ti('alerts.deliveryChannels.statusNoDevices')
                                    : ti('alerts.deliveryChannels.statusReady'),
                        },
                    ].filter((chip) => chip.status !== null).map((chip) => (
                        <span key={chip.label} className="inline-flex items-center rounded-full border border-gray-700 px-2.5 py-0.5 text-sm text-gray-300">
                            {chip.label}: {chip.status}
                        </span>
                    ))) : null}
                    <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        aria-label={ti('alerts.deliveryChannels.title')}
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
                <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-teal-800/40 bg-surface-2 px-3 py-2">
                        {/* Vivo A12: «Activar esenciales» habilitado mientras
                            todo estaba en error es un riesgo real (activa algo
                            sin saber por que canal llegara). Sin Telegram
                            leido no se puede saber que canales existen. */}
                        <Button
                            type="button"
                            variant="outline"
                            onClick={() => void enableEssentials()}
                            disabled={presetDisabled}
                            aria-busy={presetBusy}
                            className="h-auto min-h-[44px] max-w-full gap-2 whitespace-normal border-teal-700/70 py-2 text-left text-teal-200 hover:text-teal-100"
                        >
                            <Sparkles aria-hidden="true" className="h-4 w-4" />
                            {presetBusy
                                ? ti('alerts.deliveryChannels.presetApplying')
                                : ti('alerts.deliveryChannels.presetButton')}
                        </Button>
                        {telegramLoadError && !presetBusy ? (
                            <p className="text-sm text-gray-300">{ti('alerts.deliveryChannels.presetNeedsChannels')}</p>
                        ) : channelsData && !anyChannelReady && !presetBusy && blockers.length > 0 ? (
                            <p role="status" className="text-sm text-gray-300" data-testid="channels-next-step">
                                {ti('alerts.deliveryChannels.presetNextStep', { blockers: blockers.join(' · ') })}
                            </p>
                        ) : null}
                    </div>

                    {testChannels.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm text-gray-400">{ti('alerts.deliveryChannels.testTitle')}</span>
                        {testChannels.map((channel) => (
                            <Button
                                key={channel}
                                type="button"
                                variant="outline"
                                size="sm"
                                className="min-h-[44px]"
                                disabled={testBusy !== null}
                                aria-busy={testBusy === channel}
                                onClick={() => void runDeliveryTest(channel)}
                            >
                                {testBusy === channel
                                    ? ti('alerts.deliveryChannels.testSending')
                                    : ti('alerts.deliveryChannels.testButton', { channel: ti(`alerts.deliveryLabels.channel.${channel}` as const) })}
                            </Button>
                        ))}
                        {testResult ? (
                            <p role="status" className="text-sm text-gray-300" data-testid="delivery-test-result">
                                {testResultText(testResult)}
                            </p>
                        ) : null}
                    </div>
                    ) : null}

                    {instanceSetup}

                    <div className="grid gap-3 lg:grid-cols-3">
                        <PushNotifications refreshSignal={refreshSignal} />

                        <EmailNotifications refreshSignal={refreshSignal} />

                        {telegramConfigured === false && !telegramChatId ? null : (
                        <section
                            data-testid="telegram-notifications"
                            id="alertas-telegram"
                            className="rounded-lg border border-gray-700/60 bg-surface-1 p-3 space-y-2"
                        >
                            <h2 className="text-base font-semibold text-white">
                                {ti('alerts.deliveryChannels.telegramTitle')}
                            </h2>
                            {!telegramLoaded ? (
                                <p role="status" className="h-5 text-sm text-gray-400" data-testid="telegram-loading-space">{ti('alerts.deliveryChannels.telegramReading')}</p>
                            ) : telegramChatId && telegramSubs ? (
                                <fieldset className="space-y-2" disabled={telegramBusy || telegramReading || presetBusy}>
                                    <legend className="text-sm text-gray-400">
                                        {ti('alerts.deliveryChannels.telegramLegend')}
                                    </legend>
                                    {telegramSubs.map((sub) => {
                                        const key = sub.event_type as PushEventType;
                                        const labelKey = ownKey(PUSH_TYPE_LABEL_KEYS, key);
                                        return (
                                            <label
                                                key={sub.event_type}
                                                className="flex min-h-11 items-center gap-3 text-sm text-gray-200"
                                            >
                                                <input
                                                    type="checkbox"
                                                    className="size-5 shrink-0"
                                                    checked={sub.enabled}
                                                    disabled={!telegramConfigured && !sub.enabled}
                                                    onChange={(event) =>
                                                        void toggleTelegram(key, event.target.checked)
                                                    }
                                                />
                                                {labelKey ? ti(labelKey) : sub.event_type}
                                            </label>
                                        );
                                    })}
                                </fieldset>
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
                        )}
                    </div>
                </div>
            ) : null}
        </section>
    );
}
