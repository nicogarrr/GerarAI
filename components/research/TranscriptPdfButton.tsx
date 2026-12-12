'use client';

import { useState } from 'react';
import { FileDown, Loader2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

type Status = 'idle' | 'loading' | 'none' | 'error';

/**
 * Descarga el PDF de la última transcripción oficial del ticker. No todos los
 * tickers tienen una, así que el botón pide el PDF y, si no existe (404), lo
 * dice en la propia página en lugar de abrir un JSON suelto en otra pestaña.
 */
export default function TranscriptPdfButton({ ticker }: { ticker: string }) {
  const t = useT();
  const [status, setStatus] = useState<Status>('idle');

  async function download() {
    setStatus('loading');
    try {
      const response = await fetch(`/api/transcripts/${encodeURIComponent(ticker)}/pdf`, {
        cache: 'no-store',
        // A16 rendimiento: sin plazo el boton quedaba en loading para
        // siempre ante un Next/backend colgado (60 s: construir el PDF).
        signal: AbortSignal.timeout(60_000),
      });
      if (response.status === 404) {
        setStatus('none');
        return;
      }
      if (!response.ok) {
        setStatus('error');
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `transcripcion-${ticker.toLowerCase().replace(/[^a-z0-9._-]/g, '_')}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setStatus('idle');
    } catch {
      setStatus('error');
    }
  }

  return (
    <div className="flex flex-col items-start gap-1">
      <Button disabled={status === 'loading'} onClick={download} type="button" variant="outline">
        {status === 'loading' ? <Loader2 aria-hidden="true" className="animate-spin" /> : <FileDown aria-hidden="true" />}
        {t('research.transcriptButton.label')}
      </Button>
      <p aria-live="polite" className="text-xs text-gray-400" role="status">
        {status === 'none' ? t('research.transcriptButton.none') : status === 'error' ? t('research.transcriptButton.error') : ''}
      </p>
    </div>
  );
}
