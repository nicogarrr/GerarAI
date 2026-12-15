'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { updateTextSize } from '@/lib/actions/text-size.actions';
import { parseTextSizeChoice, TEXT_SIZES, TEXT_SIZE_COOKIE, type TextSize } from '@/lib/ui/text-size';

function persistTextSizeCookie(size: TextSize): boolean {
  const pair = `${TEXT_SIZE_COOKIE}=${size}`;
  try {
    document.cookie = `${pair}; path=/; max-age=31536000; samesite=lax`;
    return document.cookie.split(';').some((value) => value.trim() === pair);
  } catch {
    return false;
  }
}

type SaveState = 'idle' | 'saved' | 'saved-browser-only' | 'failed';

/**
 * Selector de tamaño de letra: pequeña / normal / grande / muy grande.
 *
 * Se aplica al momento (atributo en <html>, sin recargar) y se guarda
 * en la cuenta, con la cookie de este navegador como reflejo y
 * respaldo. Si la cuenta falla pero la cookie guarda, se dice tal
 * cual. Botones de 48 px o más, apilados en móvil sin scroll
 * horizontal y con la muestra en el tamaño real de cada opción.
 */
export default function TextSizeForm({
  initial,
  accountChoice = null,
}: {
  initial: string | null;
  accountChoice?: TextSize | null;
}) {
  const t = useT();
  const router = useRouter();
  const initialChoice = parseTextSizeChoice(initial) ?? 'normal';
  const [current, setCurrent] = useState<TextSize>(initialChoice);
  const [pending, startTransition] = useTransition();
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>('idle');
  const [prevInitialChoice, setPrevInitialChoice] = useState(initialChoice);
  if (prevInitialChoice !== initialChoice) {
    setPrevInitialChoice(initialChoice);
    setCurrent(initialChoice);
  }

  const choose = async (next: TextSize) => {
    if (saving || pending || next === current) return;
    setSaving(true);
    setSaveState('idle');
    const cookieSaved = persistTextSizeCookie(next);
    let accountSaved = false;
    try {
      const result = await updateTextSize(next);
      accountSaved = result.ok;
    } catch {
      accountSaved = false;
    }
    setSaving(false);
    if (!accountSaved && !cookieSaved) {
      setSaveState('failed');
      return;
    }
    if (!accountSaved && accountChoice !== null) {
      // La cookie es inerte si la cuenta ya tiene elección: manda la
      // cuenta al pintar. Se muestra el fallo, no un falso guardado.
      setSaveState('failed');
      return;
    }
    setCurrent(next);
    document.documentElement.dataset.textSize = next;
    setSaveState(accountSaved ? 'saved' : 'saved-browser-only');
    startTransition(() => router.refresh());
  };

  const busy = saving || pending;
  const samples: Record<TextSize, { className: string; label: string }> = {
    pequena: { className: 'text-sm', label: t('settings.textSize.options.pequena') },
    normal: { className: 'text-base', label: t('settings.textSize.options.normal') },
    grande: { className: 'text-lg', label: t('settings.textSize.options.grande') },
    'muy-grande': { className: 'text-xl', label: t('settings.textSize.options.muy-grande') },
  };
  return (
    <div data-testid="text-size-form" className="min-w-0">
      <div
        className="flex min-w-0 flex-col gap-2 sm:flex-row sm:flex-wrap"
        role="group"
        aria-label={t('settings.textSize.title')}
      >
        {TEXT_SIZES.map((size) => (
          <button
            key={size}
            type="button"
            disabled={busy}
            aria-pressed={current === size}
            onClick={() => void choose(size)}
            className={current === size
              ? 'min-h-12 w-full min-w-0 break-words rounded-lg border border-teal-400 bg-teal-400/10 px-4 py-3 text-left font-medium text-teal-200 sm:w-auto sm:flex-1'
              : 'min-h-12 w-full min-w-0 break-words rounded-lg border border-gray-700 px-4 py-3 text-left text-gray-200 hover:border-gray-500 sm:w-auto sm:flex-1'}
          >
            <span className={`block font-medium ${samples[size].className}`}>
              {samples[size].label}
            </span>
          </button>
        ))}
      </div>
      <p className="mt-3 text-base leading-7 text-gray-400">{t('settings.textSize.note')}</p>
      {saveState === 'failed' ? (
        <p role="alert" className="mt-2 text-base leading-7 text-gray-300">{t('settings.textSize.failed')}</p>
      ) : null}
      {saveState === 'saved-browser-only' ? (
        <p className="mt-2 text-base leading-7 text-gray-300" role="status">{t('settings.textSize.savedBrowserOnly')}</p>
      ) : null}
      {saveState === 'saved' ? (
        <p className="mt-2 text-base leading-7 text-teal-300" role="status">
          {busy ? t('settings.textSize.applying') : t('settings.textSize.saved')}
        </p>
      ) : null}
    </div>
  );
}
