'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import type { AlertType } from '@/lib/actions/alerts.actions';
import type { AlertChannelInfo, AlertChannelSummary } from '@/lib/alerts/channel-status';
import { useT } from '@/lib/i18n/client';

/**
 * Resumen del estado REAL de cada canal en el formulario de alerta, antes de
 * crearla: lo que el panel «Canales de entrega» ya sabe (Telegram vinculado,
 * correo con SMTP, push con dispositivos, opt-in de «Alertas de precio») se
 * enseña aquí, en vez de dejar que el usuario asuma que le llegará por el
 * canal que imagina. Sin canal externo activo se avisa de que solo
 * quedará en la app y se enlaza al panel para activarlo, pero el alta no
 * se bloquea: en la app siempre entrega. Si no se conoce el estado, se
 * ofrece volver a comprobarlo sin impedir guardar.
 */
export function AlertChannelSummary({
    summary,
    loadError,
    alertType,
    warnNoChannel,
    onGoToChannels,
    onRetryChannels,
    id,
}: {
    summary: AlertChannelSummary | null;
    loadError: boolean;
    alertType: AlertType;
    warnNoChannel: boolean;
    onGoToChannels: () => void;
    onRetryChannels: () => void;
    /** Para que Crear/Guardar se describa con este resumen cuando avisa. */
    id?: string;
}) {
    const ti = useT();
    const isPriceType =
        alertType === 'price_above' || alertType === 'price_below' || alertType === 'price_change';

    if (!summary && !loadError) {
        return (
            <div id={id} className="rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
                <p className="text-sm font-medium text-gray-200">{ti('alerts.form.channelsTitle')}</p>
                <p role="status" className="mt-1 text-sm text-gray-400">{ti('alerts.form.channelsLoading')}</p>
            </div>
        );
    }

    if (!summary) {
        return (
            <div id={id} className="rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
                <p className="text-sm font-medium text-gray-200">{ti('alerts.form.channelsTitle')}</p>
                <p className="mt-1 text-sm text-gray-300" role="alert">
                    {ti('alerts.form.channelsUnavailable')}
                </p>
                <Button type="button" variant="outline" className="mt-2 min-h-11" onClick={onRetryChannels}>
                    {ti('alerts.form.retryChannels')}
                </Button>
            </div>
        );
    }

    const channelRow = (
        label: string,
        info: AlertChannelInfo,
        text: string,
        fix?: ReactNode,
    ) => (
        <li className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="font-medium text-gray-300">{label}:</span>
            <span className={info.state === 'on' ? 'text-teal-300' : 'text-gray-400'}>{text}</span>
            {info.state !== 'on' && fix ? <span>{fix}</span> : null}
        </li>
    );

    const telegramText =
        summary.telegram.state === 'on'
            ? ti('alerts.form.channelTelegramOn')
            : summary.telegram.reason === 'server'
              ? ti('alerts.form.channelTelegramServerOff')
              : summary.telegram.reason === 'unlinked'
                ? ti('alerts.form.channelTelegramUnlinked')
                : summary.telegram.reason === 'disabled'
                  ? ti('alerts.form.channelTelegramDisabled')
                  : ti('alerts.form.channelUnknown');
    const emailText =
        summary.email.state === 'on'
            ? ti('alerts.form.channelEmailOn', { email: summary.email.email ?? '' })
            : summary.email.reason === 'server'
              ? ti('alerts.email.serverOff')
              : summary.email.reason === 'unbound'
                ? ti('alerts.email.noBinding')
                : summary.email.reason === 'disabled'
                  ? ti('alerts.form.channelEmailDisabled')
                  : ti('alerts.form.channelUnknown');
    const pushText =
        summary.push.state === 'on'
            ? ti('alerts.form.channelPushOn')
            : summary.push.reason === 'server'
              ? ti('alerts.push.serverOff')
              : summary.push.reason === 'devices'
                ? ti('alerts.form.channelPushNoDevices')
                : summary.push.reason === 'disabled'
                  ? ti('alerts.form.channelPushDisabled')
                  : ti('alerts.form.channelUnknown');

    const goToChannelsButton = (
        <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onGoToChannels}
            className="min-h-[44px] px-3 text-sm sm:min-h-9"
        >
            {ti('alerts.form.goToChannels')}
        </Button>
    );

    const showSettings = warnNoChannel || (!summary.typeOnlyApp && (
        summary.email.reason === 'disabled' || summary.push.reason === 'disabled' || summary.push.reason === 'devices'
    ));

    return (
        <div id={id} className="rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
            <p className="text-sm font-medium text-gray-200">{ti('alerts.form.channelsTitle')}</p>
            <ul className="mt-2 space-y-1.5">
                {channelRow(
                    ti('alerts.deliveryLabels.channel.inApp'),
                    summary.inApp,
                    ti('alerts.form.channelInAppOn'),
                )}
                {summary.typeOnlyApp ? (
                    <li className="text-sm text-gray-400">{ti('alerts.form.channelTypeOnlyApp')}</li>
                ) : (
                    <>
                        {channelRow(
                            ti('alerts.deliveryLabels.channel.telegram'),
                            summary.telegram,
                            telegramText,
                            summary.telegram.reason === 'unlinked' ? (
                                <Link
                                    href="/settings/conexiones"
                                    className="inline-flex min-h-[44px] items-center text-teal-400 hover:underline sm:min-h-0"
                                >
                                    {ti('alerts.deliveryChannels.telegramConnectLink')}
                                </Link>
                            ) : null,
                        )}
                        {channelRow(
                            ti('alerts.deliveryLabels.channel.email'),
                            summary.email,
                            emailText,
                        )}
                        {channelRow(
                            ti('alerts.deliveryLabels.channel.push'),
                            summary.push,
                            pushText,
                        )}
                    </>
                )}
            </ul>
            {loadError && !summary.typeOnlyApp ? <p role="status" className="mt-2 text-sm text-gray-300">{ti('alerts.form.channelsError')}</p> : null}
            <p className="mt-2 text-sm text-gray-400">
                {isPriceType ? ti('alerts.form.repeatPrice') : ti('alerts.form.repeatEvent')}
            </p>
            {warnNoChannel ? (
                <div className="mt-3 rounded-md border border-gray-600/40 bg-gray-500/10 px-3 py-2" role="alert">
                    <p className="text-sm text-gray-300">
                        {summary.allServerOff ? ti('alerts.form.noChannelServer') : ti('alerts.form.noChannel')}
                    </p>
                </div>
            ) : null}
            {showSettings ? <div className="mt-2">{goToChannelsButton}</div> : null}
        </div>
    );
}
