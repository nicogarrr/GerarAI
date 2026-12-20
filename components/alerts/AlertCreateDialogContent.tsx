'use client';

import type { RefObject } from 'react';
import { RefreshCcw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { AlertChannelSummary } from '@/components/alerts/AlertChannelSummary';
import { AlertFormFields } from '@/components/alerts/AlertFormFields';
import type { AlertTickerQuote, CreateAlertInput } from '@/lib/actions/alerts.actions';
import type { AlertChannelSummary as AlertChannelSummaryType } from '@/lib/alerts/channel-status';
import { useT } from '@/lib/i18n/client';

export default function AlertCreateDialogContent({
    formData,
    setFormData,
    onQuoteChange,
    createSummary,
    channelsLoadError,
    createAllOff,
    channelsUnknown,
    createError,
    createErrorRef,
    creating,
    createQuoteMissing,
    onClose,
    onCreate,
    onGoToChannels,
    onRetryChannels,
}: {
    formData: CreateAlertInput;
    setFormData: (next: CreateAlertInput) => void;
    onQuoteChange: (symbol: string, quote: AlertTickerQuote | null, checked: boolean) => void;
    createSummary: AlertChannelSummaryType | null;
    channelsLoadError: boolean;
    createAllOff: boolean;
    channelsUnknown: boolean;
    createError: string | null;
    createErrorRef: RefObject<HTMLDivElement | null>;
    creating: boolean;
    createQuoteMissing: boolean;
    onClose: () => void;
    onCreate: () => void;
    onGoToChannels: () => void;
    onRetryChannels: () => void;
}) {
    const ti = useT();
    return (
        <DialogContent
            className="surface-card bg-surface-1 border-gray-700 max-h-[90dvh] overflow-y-auto w-[calc(100vw-2rem)] sm:max-w-md"
            onEscapeKeyDown={onClose}
        >
            <DialogHeader>
                <DialogTitle className="text-gray-100">{ti('alerts.create')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {ti('alerts.dialog.description')}
                </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 mt-4">
                <AlertFormFields
                    ids={{ symbol: 'symbol', type: 'type', operator: 'operator', value: 'value', severity: 'severity' }}
                    value={formData}
                    onChange={setFormData}
                    onQuoteChange={onQuoteChange}
                />
                <AlertChannelSummary
                    id="alerts-create-channel-summary"
                    summary={createSummary}
                    loadError={channelsLoadError}
                    alertType={formData.type}
                    warnNoChannel={createAllOff}
                    onGoToChannels={onGoToChannels}
                    onRetryChannels={onRetryChannels}
                />
                {createError ? (
                    <div
                        ref={createErrorRef}
                        role="alert"
                        tabIndex={-1}
                        className="rounded-md border border-gray-600/40 bg-gray-500/10 p-3 text-sm text-gray-300 outline-none"
                    >
                        <p>{createError}</p>
                        <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={onCreate}
                            disabled={creating}
                            title={creating ? ti('alerts.disabledBusy') : undefined}
                            className="mt-2 gap-2 border-gray-600/50 text-gray-300 hover:text-gray-200"
                        >
                            <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                            {ti('common.actions.retry')}
                        </Button>
                    </div>
                ) : null}
                {createQuoteMissing ? (
                    <p id="alerts-create-quote-required" role="status" className="text-sm text-gray-300">
                        {ti('alerts.form.priceQuoteRequired')}
                    </p>
                ) : null}
                <Button onClick={onCreate} disabled={creating || createQuoteMissing} aria-busy={creating}
                    aria-describedby={createQuoteMissing ? 'alerts-create-quote-required' : createAllOff || channelsUnknown ? 'alerts-create-channel-summary' : undefined}
                    title={creating ? ti('alerts.disabledBusy') : createQuoteMissing ? ti('alerts.form.priceQuoteRequired') : undefined}
                    className="w-full min-h-[44px] text-sm">
                    {ti('alerts.create')}
                </Button>
            </div>
        </DialogContent>
    );
}
