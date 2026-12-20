'use client';

import type { RefObject } from 'react';
import { Button } from '@/components/ui/button';
import { DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { AlertChannelSummary } from '@/components/alerts/AlertChannelSummary';
import { AlertFormFields } from '@/components/alerts/AlertFormFields';
import type { CreateAlertInput } from '@/lib/actions/alerts.actions';
import type { AlertChannelSummary as AlertChannelSummaryType } from '@/lib/alerts/channel-status';
import { useT } from '@/lib/i18n/client';

export default function AlertEditDialogContent({
    titleDescription,
    editData,
    setEditData,
    editSummary,
    channelsLoadError,
    channelsUnknown,
    editError,
    editErrorRef,
    saving,
    onClose,
    onSave,
    onGoToChannels,
    onRetryChannels,
}: {
    titleDescription: string;
    editData: CreateAlertInput | null;
    setEditData: (next: CreateAlertInput) => void;
    editSummary: AlertChannelSummaryType | null;
    channelsLoadError: boolean;
    channelsUnknown: boolean;
    editError: string | null;
    editErrorRef: RefObject<HTMLDivElement | null>;
    saving: boolean;
    onClose: () => void;
    onSave: () => void;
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
                <DialogTitle className="text-gray-100">{ti('alerts.edit.title')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {titleDescription}
                </DialogDescription>
            </DialogHeader>
            {editData ? (
                <div className="space-y-4 mt-4">
                    <AlertFormFields
                        ids={{ symbol: 'edit-symbol', type: 'edit-type', operator: 'edit-operator', value: 'edit-value', severity: 'edit-severity' }}
                        value={editData}
                        onChange={setEditData}
                    />
                    <AlertChannelSummary
                        id="alerts-edit-channel-summary"
                        summary={editSummary}
                        loadError={channelsLoadError}
                        alertType={editData.type}
                        warnNoChannel={false}
                        onGoToChannels={onGoToChannels}
                        onRetryChannels={onRetryChannels}
                    />
                    {editError ? (
                        <div
                            ref={editErrorRef}
                            role="alert"
                            tabIndex={-1}
                            className="rounded-md border border-gray-600/40 bg-gray-500/10 p-3 text-sm text-gray-300 outline-none"
                        >
                            {editError}
                        </div>
                    ) : null}
                    <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                        <Button
                            type="button"
                            variant="outline"
                            onClick={onClose}
                            className="min-h-[44px] sm:min-h-0"
                        >
                            {ti('common.actions.cancel')}
                        </Button>
                        <Button
                            type="button"
                            onClick={onSave}
                            disabled={saving}
                            aria-busy={saving}
                            aria-describedby={channelsUnknown ? 'alerts-edit-channel-summary' : undefined}
                            title={saving ? ti('alerts.disabledBusy') : undefined}
                            className="min-h-[44px] sm:min-h-0"
                        >
                            {ti('common.actions.save')}
                        </Button>
                    </div>
                </div>
            ) : null}
        </DialogContent>
    );
}
