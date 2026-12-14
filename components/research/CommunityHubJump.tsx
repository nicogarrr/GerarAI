'use client';

import { useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowRight } from 'lucide-react';

import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { useT } from '@/lib/i18n/client';
import { looksLikeTicker } from '@/lib/research/ticker-shape';

/**
 * Salto directo al foro de una cotizada desde el hub de Comunidad.
 * Reutiliza el buscador compartido con autocompletado (ticker o nombre):
 * elegir una sugerencia abre su foro al momento, sin teclear el ticker
 * entero ni pulsar después «Abrir foro». El botón sigue para quien
 * escriba un ticker válido a mano; que la empresa exista lo decide el
 * foro (404 honesto allí).
 */
export function CommunityHubJump() {
  const t = useT();
  const router = useRouter();
  const submitTicker = useRef<() => void>(null);
  const [ticker, setTicker] = useState('');
  const [invalid, setInvalid] = useState(false);

  function openForum(raw: string) {
    const symbol = raw.trim().toUpperCase();
    if (!looksLikeTicker(symbol)) {
      setInvalid(true);
      return;
    }
    router.push(`/research/${encodeURIComponent(symbol)}/foro`);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    // Un nombre corto («NVIDIA») también tiene forma de ticker. El botón
    // debe confirmar la misma sugerencia que Intro, no el texto en bruto.
    submitTicker.current?.();
  }

  return (
    <form onSubmit={submit} noValidate>
      <label className="text-sm font-medium text-gray-200" htmlFor="community-ticker">
        {t('research.forum.hubJumpLabel')}
      </label>
      <p className="mt-1 text-sm leading-6 text-gray-400">
        {t('research.forum.hubJumpHint')}
      </p>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row">
        <div className="w-full min-w-0 flex-1">
          <TickerSearchInput
            id="community-ticker"
            ariaLabel={t('research.forum.hubJumpLabel')}
            className="min-h-11 w-full rounded-lg border border-gray-700 bg-surface-0 px-3 text-base uppercase text-gray-100 placeholder:normal-case placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400"
            describedBy={invalid ? 'community-ticker-error' : undefined}
            dropdownSide="bottom"
            submitRef={submitTicker}
            invalid={invalid}
            onEnterWithoutResults={openForum}
            onSelect={(stock) => openForum(stock.symbol)}
            onValueChange={(value) => { setTicker(value.toUpperCase()); setInvalid(false); }}
            placeholder={t('research.forum.hubJumpPlaceholder')}
            value={ticker}
          />
        </div>
        <button
          className="inline-flex min-h-11 w-full shrink-0 items-center justify-center gap-2 rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 sm:w-auto"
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
