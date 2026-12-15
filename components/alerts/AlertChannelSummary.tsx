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
            <div id={id} className="min-w-0 max-w-full overflow-x-hidden rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
                <p className="text-sm font-medium text-gray-200">{ti('alerts.form.channelsTitle')}</p>
                <p role="status" className="mt-1 text-sm text-gray-400">{ti('alerts.form.channelsLoading')}</p>
            </div>
        );
    }

    if (!summary) {
        return (
            <div id={id} className="min-w-0 max-w-full overflow-x-hidden rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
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

    // Un solo bloque compacto, no una fila por canal: el estado de cada
    // canal va en la misma frase, separada por «·», y se ajusta al ancho
    // (sin scroll horizontal en móvil). El texto ya nombra el canal, así
    // que no se antepone ninguna etiqueta duplicada.
    const channelPart = (
        info: AlertChannelInfo,
        text: string,
        fix?: ReactNode,
    ) => (
        <span className="min-w-0 break-words">
            <span className={info.state === 'on' ? 'text-teal-300' : 'text-gray-400'}>{text}</span>
            {info.state !== 'on' && fix ? <> {fix}</> : null}
        </span>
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
            className="min-h-11 px-3 text-sm"
        >
            {ti('alerts.form.goToChannels')}
        </Button>
    );

    const showSettings = warnNoChannel || (!summary.typeOnlyApp && (
        summary.email.reason === 'disabled' || summary.push.reason === 'disabled' || summary.push.reason === 'devices'
    ));

    // Densidad progresiva en la misma pantalla: primero el resumen llano
    // y el siguiente paso (principiante), y el detalle canal a canal tras
    // un desplegable con objetivo táctil de 44 px (intermedio/experto).
    // Sin scroll horizontal: todo se ajusta y parte palabras largas.
    const plainHeadline = summary.hasActiveOutbound
        ? ti('alerts.form.channelsPlainActive')
        : ti('alerts.form.channelsPlainOnlyApp');

    return (
        <div id={id} className="min-w-0 max-w-full overflow-x-hidden rounded-lg border border-gray-700/60 bg-surface-2/40 px-3 py-2.5">
            <p className="break-words text-sm font-medium leading-relaxed text-gray-200" role={warnNoChannel ? 'alert' : undefined}>
                {plainHeadline}
            </p>
            <details className="group">
                <summary className="flex min-h-11 cursor-pointer list-none items-center break-words text-sm text-teal-300 hover:underline [&::-webkit-details-marker]:hidden">
                    {ti('alerts.form.channelsDetail')}
                </summary>
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1 pb-1 text-sm leading-relaxed">
                    <span className="font-medium text-gray-200">{ti('alerts.form.channelsTitle')}:</span>
                    {channelPart(
                        summary.inApp,
                        ti('alerts.form.channelInAppOn'),
                    )}
                    {summary.typeOnlyApp ? (
                        <span className="min-w-0 break-words text-gray-400">· {ti('alerts.form.channelTypeOnlyApp')}</span>
                    ) : (
                        <>
                            <span aria-hidden="true" className="text-gray-600">·</span>
                            {channelPart(
                                summary.telegram,
                                telegramText,
                                summary.telegram.reason === 'unlinked' ? (
                                    <Link
                                        href="/settings/conexiones"
                                        className="inline-flex min-h-11 items-center break-words text-teal-400 hover:underline"
                                    >
                                        {ti('alerts.deliveryChannels.telegramConnectLink')}
                                    </Link>
                                ) : null,
                            )}
                            <span aria-hidden="true" className="text-gray-600">·</span>
                            {channelPart(
                                summary.email,
                                emailText,
                            )}
                            <span aria-hidden="true" className="text-gray-600">·</span>
                            {channelPart(
                                summary.push,
                                pushText,
                            )}
                        </>
                    )}
                </p>
            </details>
            {loadError && !summary.typeOnlyApp ? <p role="status" className="mt-1 break-words text-sm text-gray-300">{ti('alerts.form.channelsError')}</p> : null}
            <p className="break-words text-sm text-gray-400">
                {isPriceType ? ti('alerts.form.repeatPrice') : ti('alerts.form.repeatEvent')}
            </p>
            {showSettings ? <div className="mt-2">{goToChannelsButton}</div> : null}
        </div>
    );
}
