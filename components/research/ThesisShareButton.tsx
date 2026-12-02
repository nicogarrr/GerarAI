'use client';

import { useState } from 'react';
import { Check, Link2, Loader2, Trash2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useT } from '@/lib/i18n/client';
import {
  createThesisShareLink,
  revokeThesisShareLinks,
} from '@/lib/actions/thesis-share.actions';

/**
 * Enlace publico revocable de una tesis publicada. El token solo se puede
 * mostrar al crearlo (en la base de datos vive su hash), asi que tras recargar
 * la unica accion posible es generar otro o revocar.
 */
export default function ThesisShareButton({
  ticker,
  initialActive,
}: {
  ticker: string;
  initialActive: boolean;
}) {
  const t = useT();
  const [active, setActive] = useState(initialActive);
  const [url, setUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState<'create' | 'revoke' | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setBusy('create');
    setError(null);
    setCopied(false);
    const result = await createThesisShareLink(ticker);
    setBusy(null);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    setActive(true);
    setUrl(`${window.location.origin}${result.path}`);
  }

  async function revoke() {
    setBusy('revoke');
    setError(null);
    const result = await revokeThesisShareLinks(ticker);
    setBusy(null);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    setActive(false);
    setUrl(null);
  }

  async function copy() {
    if (!url) return;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
    } catch {
      setError(t('research.thesisDoc.shareCopyFailed'));
    }
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <Button
        className="font-medium"
        disabled={busy !== null}
        onClick={create}
        size="sm"
        type="button"
        variant="outline"
      >
        {busy === 'create' ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <Link2 aria-hidden="true" className="h-4 w-4" />}
        {active ? t('research.thesisDoc.shareRegenerate') : t('research.thesisDoc.shareCreate')}
      </Button>
      {active ? (
        <Button
          className="font-medium"
          disabled={busy !== null}
          onClick={revoke}
          size="sm"
          type="button"
          variant="ghost"
        >
          {busy === 'revoke' ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" /> : <Trash2 aria-hidden="true" className="h-4 w-4" />}
          {t('research.thesisDoc.shareRevoke')}
        </Button>
      ) : null}
      {url ? (
        <div className="flex min-w-0 flex-1 basis-full items-center gap-2 sm:basis-auto">
          <Input
            aria-label={t('research.thesisDoc.shareUrlLabel')}
            className="min-h-11 min-w-0 flex-1 text-base sm:min-h-0 sm:h-9 sm:text-xs"
            readOnly
            value={url}
          />
          <Button className="font-medium" onClick={copy} size="sm" type="button" variant="secondary">
            {copied ? <Check aria-hidden="true" className="h-4 w-4" /> : null}
            {copied ? t('research.thesisDoc.shareCopied') : t('research.thesisDoc.shareCopy')}
          </Button>
        </div>
      ) : null}
      {active && !url ? (
        <p className="basis-full text-xs text-gray-500">{t('research.thesisDoc.shareActiveHint')}</p>
      ) : null}
      <p className="basis-full text-xs text-gray-500">{t('research.thesisDoc.sharePublicHint')}</p>
      {error ? (
        <p className="basis-full text-xs text-amber-300" role="alert">{error}</p>
      ) : null}
    </div>
  );
}
