'use client';

import dynamic from 'next/dynamic';
import { useState } from 'react';
import { FileSpreadsheet } from 'lucide-react';
import { useLazyDialog } from '@/hooks/useLazyDialog';
import { Button } from '@/components/ui/button';
import { Dialog, DialogTrigger } from '@/components/ui/dialog';
import { useT } from '@/lib/i18n/client';
import { useOpenFromQuery } from '@/hooks/useOpenFromQuery';
import { OPEN_IMPORT_DIALOG_PARAM } from '@/lib/portfolio/add-dialog-link';

const loadImportBrokerDialog = () => import('./ImportBrokerDialogContent');
const ImportBrokerDialogContent = dynamic(loadImportBrokerDialog, { loading: () => null });

/**
 * Importar extracto de bróker (Trade Republic, DEGIRO, MyInvestor/Inversis,
 * XTB, IBKR Activity): gatillo eager con carga diferida del diálogo.
 */
export default function ImportBrokerButton() {
    const ti = useT();
    const { open, openedOnce, onOpenChange, openDialog, setOpen } = useLazyDialog();
    const [busy, setBusy] = useState<'preview' | 'commit' | null>(null);

    useOpenFromQuery(() => openDialog(), OPEN_IMPORT_DIALOG_PARAM);

    return (
        <Dialog
            open={open}
            onOpenChange={(next) => {
                if (busy) return;
                onOpenChange(next);
            }}
        >
            <DialogTrigger asChild>
                <Button
                    variant="outline"
                    size="sm"
                    onPointerDown={() => void loadImportBrokerDialog()}
                    onFocus={() => void loadImportBrokerDialog()}
                    className="min-h-11 border-gray-600 text-gray-200 sm:min-h-8"
                >
                    <FileSpreadsheet className="mr-2 h-4 w-4" aria-hidden="true" />
                    {ti('portfolio.importBroker.cta')}
                </Button>
            </DialogTrigger>
            {openedOnce && open ? (
                <ImportBrokerDialogContent
                    busy={busy}
                    setBusy={setBusy}
                    onClose={() => setOpen(false)}
                />
            ) : null}
        </Dialog>
    );
}
