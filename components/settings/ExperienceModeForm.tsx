'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import {
  EXPERIENCE_MODES,
  EXPERIENCE_MODE_COOKIE,
  parseExperienceMode,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';

/**
 * Selector principiante/avanzado (Ajustes > Perfil). Escribe la cookie
 * `gerarai_experience_mode` y pide re-render al servidor, como el
 * idioma: el layout vuelve a pintar ya en el modo elegido.
 * Ningún modo oculta módulos ni datos: principiante explica en lenguaje
 * llano y pliega el detalle técnico; avanzado lo muestra de entrada.
 */
export default function ExperienceModeForm({ initial }: { initial: string | null }) {
  const t = useT();
  const router = useRouter();
  const [current, setCurrent] = useState<ExperienceMode>(() => parseExperienceMode(initial));
  const [pending, startTransition] = useTransition();
  const [saved, setSaved] = useState(false);

  const choose = (next: ExperienceMode) => {
    if (pending || next === current) return;
    document.cookie = `${EXPERIENCE_MODE_COOKIE}=${next}; path=/; max-age=31536000; samesite=lax`;
    setCurrent(next);
    setSaved(true);
    startTransition(() => router.refresh());
  };

  return (
    <div data-testid="experience-mode-form">
      <div className="flex flex-wrap gap-2" role="group" aria-label={t('settings.experience.title')}>
        {EXPERIENCE_MODES.map((mode) => (
          <button
            key={mode}
            type="button"
            disabled={pending}
            aria-pressed={current === mode}
            onClick={() => choose(mode)}
            className={current === mode
              ? 'min-h-11 rounded-lg border border-teal-400 bg-teal-400/10 px-3 py-2 text-sm font-medium text-teal-200'
              : 'min-h-11 rounded-lg border border-gray-700 px-3 py-2 text-sm text-gray-300 hover:border-gray-500'}
          >
            {t(`settings.experience.options.${mode}`)}
          </button>
        ))}
      </div>
      <p className="mt-3 text-sm leading-6 text-gray-400">
        {t(`settings.experience.hints.${current}`)}
      </p>
      <p className="mt-2 text-sm leading-6 text-gray-500">{t('settings.experience.note')}</p>
      {saved ? (
        <p className="mt-2 text-sm text-teal-300" role="status">
          {pending ? t('settings.experience.applying') : t('settings.experience.saved')}
        </p>
      ) : null}
    </div>
  );
}
