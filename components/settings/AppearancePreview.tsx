'use client';

import { useId, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { APPEARANCES, persistAppearance, type Appearance } from '@/lib/ui/appearance';

export default function AppearancePreview({ initial }: { initial: Appearance }) {
  const t = useT();
  const id = useId();
  const [current, setCurrent] = useState(initial);
  const [persistFailed, setPersistFailed] = useState(false);

  function choose(next: Appearance) {
    setCurrent(next);
    setPersistFailed(!persistAppearance(next));
  }

  return (
    <section id="apariencia" data-appearance-preview={current} aria-labelledby={`${id}-title`} className="scroll-mt-24 rounded-xl border border-border bg-card p-4 text-card-foreground sm:p-5 lg:p-6">
      <h2 id={`${id}-title`} className="text-lg font-semibold">{t('settings.appearance.title')}</h2>
      <p id={`${id}-scope`} className="mt-2 text-base text-muted-foreground">{t('settings.appearance.previewScope')}</p>
      <fieldset aria-describedby={`${id}-scope`} className="mt-4">
        <legend className="text-sm font-medium">{t('settings.appearance.label')}</legend>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          {APPEARANCES.map((appearance) => (
            <label key={appearance} className="flex min-h-12 cursor-pointer items-center gap-3 rounded-lg border border-input px-3 py-2 has-checked:bg-muted has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring">
              <input type="radio" name={`appearance-${id}`} checked={current === appearance} onChange={() => choose(appearance)} className="size-5 shrink-0 accent-primary" />
              {t(appearance === 'dark' ? 'settings.appearance.dark' : 'settings.appearance.light')}
            </label>
          ))}
        </div>
      </fieldset>
      <p role="status" className={persistFailed ? 'mt-3 text-sm text-muted-foreground' : 'sr-only'}>
        {persistFailed ? t('settings.appearance.persistError') : ''}
      </p>
    </section>
  );
}
