'use client';

import dynamic from 'next/dynamic';
import { useState } from 'react';
import { ImagePlus } from 'lucide-react';
import { useLazyDialog } from '@/hooks/useLazyDialog';
import { Button } from '@/components/ui/button';
import { Dialog, DialogTrigger } from '@/components/ui/dialog';
import { useT } from '@/lib/i18n/client';
import type { TranslateFn as TFunction } from '@/lib/i18n/translate';
import { createFormatters, type Formatters } from '@/lib/format';
import { t } from '@/lib/i18n/t';

const esT: TFunction = t;
const esF = createFormatters('es');

const loadImportImageDialog = () => import('./ImportImageDialogContent');
const ImportImageDialogContent = dynamic(loadImportImageDialog, { loading: () => null });

/** Toast de confirmación: concordancia del locale («1 posición importada»). */
export function importedPositionsMessage(imported: number, ti: TFunction = esT, f: Formatters = esF): string {
    const n = f.formatNumber(imported, { maximumFractionDigits: 0 });
    return ti(imported === 1 ? 'portfolio.importImage.importedOne' : 'portfolio.importImage.importedMany', { n });
}

export default function ImportImageButton() {
    const ti = useT();
    const { open, openedOnce, onOpenChange, setOpen } = useLazyDialog();
    const [busy, setBusy] = useState(false);

    return (
        <Dialog open={open} onOpenChange={(next) => { if (!busy) onOpenChange(next); }}>
            <DialogTrigger asChild>
                <Button
                    variant="outline"
                    size="sm"
                    onPointerDown={() => void loadImportImageDialog()}
                    onFocus={() => void loadImportImageDialog()}
                    className="min-h-11 border-gray-600 text-gray-200 sm:min-h-8"
                >
                    <ImagePlus className="mr-2 h-4 w-4" aria-hidden="true" />
                    {ti('portfolio.importImage.cta')}
                </Button>
            </DialogTrigger>
            {openedOnce && open ? (
                <ImportImageDialogContent
                    open={open}
                    busy={busy}
                    setBusy={setBusy}
                    onClose={() => setOpen(false)}
                    importedPositionsMessage={importedPositionsMessage}
                />
            ) : null}
        </Dialog>
    );
}
