'use client';

import { useState } from 'react';

import { useSetExperienceMode } from '@/components/ui/experience-mode';
import { useT } from '@/lib/i18n/client';
import {
  EXPERIENCE_MODES,
  EXPERIENCE_MODE_COOKIE,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';
import {
  TEXT_SIZES,
  TEXT_SIZE_COOKIE,
  type TextSize,
} from '@/lib/ui/text-size';

function persistCookie(name: string, value: string) {
  try {
    document.cookie = `${name}=${value}; path=/; max-age=31536000; samesite=lax`;
  } catch {
    // Sin cookies el cambio se aplica en esta visita igualmente; no hay
    // nada que anunciar porque no se prometió guardado en ese caso.
  }
}

// Let a whole option move to the next row before squeezing its label.
const OPTION_BASE =
  'min-h-12 max-w-full flex-auto whitespace-normal rounded-lg border px-3 py-2 text-base';
const OPTION_ON = 'border-teal-400 bg-teal-400/10 font-medium text-teal-200';
const OPTION_OFF = 'border-gray-700 text-gray-200 hover:border-gray-500';

/**
 * Nivel de detalle y tamaño de letra antes de tener cuenta.
 *
 * Auditoría principiante/50 años: Simple y la letra grande llegaban
 * tras el login (Ajustes > Perfil), justo cuando quien más los
 * necesita todavía no ha entrado. Este selector vive en el primer
 * pantallazo de la portada y al principio del ejemplo público:
 * - se aplica al momento (contexto de nivel y atributo de letra en
 *   <html>, sin recargar),
 * - se guarda en las cookies de este navegador, que el layout raíz ya
 *   lee al pintar cualquier página pública,
 * - y la cuenta lo hereda al registrarse si no tiene elección propia
 *   (lib/ui/reading-prefs.ts + InheritReadingPrefs en el layout de la
 *   app), así no hay que volver a elegirlo dentro.
 *
 * Botones de 48 px o más y texto base: pensado también para quien usa
 * poco el móvil. Ningún nivel ni tamaño oculta datos ni cifras.
 */
export default function PublicReadingPrefs({
  initialMode,
  initialTextSize,
  className = '',
}: {
  initialMode: ExperienceMode;
  initialTextSize: TextSize;
  className?: string;
}) {
  const t = useT();
  const setExperienceMode = useSetExperienceMode();
  const [mode, setMode] = useState<ExperienceMode>(initialMode);
  const [textSize, setTextSize] = useState<TextSize>(initialTextSize);

  const chooseMode = (next: ExperienceMode) => {
    setMode(next);
    persistCookie(EXPERIENCE_MODE_COOKIE, next);
    setExperienceMode(next);
  };

  const chooseTextSize = (next: TextSize) => {
    setTextSize(next);
    persistCookie(TEXT_SIZE_COOKIE, next);
    document.documentElement.setAttribute('data-text-size', next);
  };

  const sampleClass: Record<TextSize, string> = {
    pequena: 'text-sm',
    normal: 'text-base',
    grande: 'text-lg',
    'muy-grande': 'text-xl',
  };

  return (
    <div
      data-testid="public-reading-prefs"
      className={`rounded-2xl border border-gray-800 bg-surface-1 p-4 text-left sm:p-5 ${className}`}
    >
      <p className="text-base font-semibold leading-7 text-gray-100">
        {t('landing.hero.prefs.title')}
      </p>
      <p className="mt-1 text-base leading-7 text-gray-400">
        {t('landing.hero.prefs.body')}
      </p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <div>
          <p className="text-base font-medium text-gray-200">
            {t('settings.experience.title')}
          </p>
          <div
            className="mt-2 flex flex-wrap gap-2"
            role="group"
            aria-label={t('settings.experience.title')}
          >
            {EXPERIENCE_MODES.map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={mode === option}
                onClick={() => chooseMode(option)}
                className={`${OPTION_BASE} ${mode === option ? OPTION_ON : OPTION_OFF}`}
              >
                {t(`settings.experience.options.${option}`)}
              </button>
            ))}
          </div>
        </div>
        <div>
          <p className="text-base font-medium text-gray-200">
            {t('settings.textSize.title')}
          </p>
          <div
            className="mt-2 flex flex-wrap gap-2"
            role="group"
            aria-label={t('settings.textSize.title')}
          >
            {TEXT_SIZES.map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={textSize === option}
                onClick={() => chooseTextSize(option)}
                className={`${OPTION_BASE} ${textSize === option ? OPTION_ON : OPTION_OFF}`}
              >
                <span className={sampleClass[option]}>
                  {t(`settings.textSize.options.${option}`)}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
