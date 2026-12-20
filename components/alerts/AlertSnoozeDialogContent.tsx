'use client';

import { Button } from '@/components/ui/button';
import { DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useT } from '@/lib/i18n/client';

export default function AlertSnoozeDialogContent({
    titleDescription,
    minDate,
    snoozeDate,
    setSnoozeDate,
    snoozing,
    onClose,
    onConfirm,
}: {
    titleDescription: string;
    minDate: string;
    snoozeDate: string;
    setSnoozeDate: (value: string) => void;
    snoozing: boolean;
    onClose: () => void;
    onConfirm: () => void;
}) {
    const ti = useT();
    return (
        <DialogContent className="surface-card bg-surface-1 border-gray-700 w-[calc(100vw-2rem)] sm:max-w-md">
            <DialogHeader>
                <DialogTitle className="text-gray-100">{ti('alerts.snooze.title')}</DialogTitle>
                <DialogDescription className="text-gray-400">
                    {titleDescription}
                </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 mt-4">
                <div>
                    <Label htmlFor="snooze-until" className="text-gray-300">{ti('alerts.snooze.until')}</Label>
                    <Input
                        id="snooze-until"
                        type="date"
                        min={minDate}
                        value={snoozeDate}
                        onChange={(event) => setSnoozeDate(event.target.value)}
                        className="bg-surface-2 border-gray-600 text-gray-100 tabular-nums h-11 text-base sm:h-9 sm:text-sm"
                    />
                    <p className="mt-1 text-sm text-gray-400">{ti('alerts.snooze.note')}</p>
                </div>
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
                        onClick={onConfirm}
                        disabled={snoozing}
                        aria-busy={snoozing}
                        title={snoozing ? ti('alerts.disabledBusy') : undefined}
                        className="min-h-[44px] sm:min-h-0"
                    >
                        {ti('alerts.snooze.confirm')}
                    </Button>
                </div>
            </div>
        </DialogContent>
    );
}
