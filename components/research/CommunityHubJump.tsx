'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowRight } from 'lucide-react';

import { useT } from '@/lib/i18n/client';
import { looksLikeTicker } from '@/lib/research/ticker-shape';

/**
 * Salto directo al foro de una cotizada desde el hub de Comunidad.
 * La forma del ticker se valida aquí solo para no navegar a una ruta
 * muerta; que la empresa exista lo decide el foro (404 honesto allí).
 */
export function CommunityHubJump() {
  const t = useT();
  const router = useRouter();
  const [ticker, setTicker] = useState('');
  const [invalid, setInvalid] = useState(false);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const symbol = ticker.trim().toUpperCase();
    if (!looksLikeTicker(symbol)) {
      setInvalid(true);
      return;
    }
    router.push(`/research/${encodeURIComponent(symbol)}/foro`);
  }

  return (
    <form onSubmit={submit} noValidate>
      <label className="text-sm font-medium text-gray-200" htmlFor="community-ticker">
        {t('research.forum.hubJumpLabel')}
      </label>
      <div className="mt-2 flex flex-wrap gap-2">
        <input
          id="community-ticker"
          aria-describedby={invalid ? 'community-ticker-error' : undefined}
          aria-invalid={invalid || undefined}
          autoCapitalize="characters"
          autoComplete="off"
          className="min-h-11 w-48 rounded-lg border border-gray-700 bg-surface-0 px-3 text-base uppercase text-gray-100 placeholder:normal-case placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400"
          onChange={(event) => { setTicker(event.target.value); setInvalid(false); }}
          placeholder={t('research.forum.hubJumpPlaceholder')}
          value={ticker}
        />
        <button
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700"
          type="submit"
        >
          {t('research.forum.hubJumpAction')}
          <ArrowRight aria-hidden className="size-4" />
        </button>
      </div>
      {invalid && (
        <p className="mt-2 text-sm text-red-300" id="community-ticker-error" role="alert">
          {t('research.forum.hubJumpInvalid')}
        </p>
      )}
    </form>
  );
}
