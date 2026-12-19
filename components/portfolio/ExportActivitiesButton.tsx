'use client';

import { useState } from 'react';
import { Download } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { Button } from '@/components/ui/button';
import { exportActivities } from '@/lib/actions/broker-import.actions';
import { downloadBlob } from '@/lib/download-blob';
import { useT } from '@/lib/i18n/client';

/** Descarga el libro de operaciones portable (gerarai.activities v1). */
export default function ExportActivitiesButton() {
    const ti = useT();
    const [busy, setBusy] = useState(false);

    async function download() {
        setBusy(true);
        try {
            const document = await exportActivities();
            downloadBlob(
                'gerarai-activities.json',
                new Blob([JSON.stringify(document, null, 2)], { type: 'application/json' }),
            );
        } catch (error) {
            toast.error(error instanceof Error && error.message ? error.message : ti('portfolio.importBroker.errorGeneric'));
        } finally {
            setBusy(false);
        }
    }

    return (
        <Button
            variant="outline"
            size="sm"
            onClick={download}
            disabled={busy}
            aria-busy={busy}
            className="h-11 border-gray-600 text-gray-300 hover:bg-gray-700 hover:text-white"
        >
            <Download aria-hidden="true" className="mr-2 h-4 w-4" />
            {ti('portfolio.portableExport.cta')}
        </Button>
    );
}
