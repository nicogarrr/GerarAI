'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { updateExperienceMode } from '@/lib/actions/experience-mode.actions';
import {
  EXPERIENCE_MODES,
  EXPERIENCE_MODE_COOKIE,
  parseExperienceModeChoice,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';

function persistExperienceCookie(mode: ExperienceMode): boolean {
  const pair = `${EXPERIENCE_MODE_COOKIE}=${mode}`;
  try {
    document.cookie = `${pair}; path=/; max-age=31536000; samesite=lax`;
    return document.cookie.split(';').some(value => value.trim() === pair);
  } catch {
    return false;
  }
}

type SaveState = 'idle' | 'saved' | 'saved-browser-only' | 'failed';

/**
 * Selector de nivel de detalle: Simple / Intermedio / Experto.
 *
 * Se usa en dos sitios con la misma elección guardada:
 * - Onboarding («Primeros pasos», primer uso): sin nivel preseleccionado,
 *   cada opción explica en lenguaje llano qué verá; al elegir, la
 *   elección queda hecha y el selector se retira dejando constancia.
 * - Ajustes > Perfil: cambio posterior, con el nivel actual marcado.
 *
 * Persistencia: cuenta primero (sigue al usuario entre dispositivos) y
 * cookie de este navegador como reflejo. Si la cuenta falla pero la
 * cookie guarda, se dice tal cual («solo en este navegador»); si la
 * cookie está bloqueada pero la cuenta guarda, la elección vale igual
 * porque el layout lee la cuenta. Ningún nivel oculta ni cambia datos
 * ni cifras: solo cambia cuánto contexto acompaña a cada dato.
 *
 * Pensado también para quien usa poco el móvil: opciones apiladas a
 * ancho completo en móvil, objetivo táctil de 48 px o más, texto base
 * y sin scroll horizontal.
 */
export default function ExperienceModeForm({
  initial,
  variant = 'settings',
}: {
  /** Elección guardada (cuenta o cookie); null = todavía no ha elegido. */
  initial: string | null;
  variant?: 'settings' | 'onboarding';
}) {
  const t = useT();
  const router = useRouter();
  const [current, setCurrent] = useState<ExperienceMode | null>(() => parseExperienceModeChoice(initial));
  const [pending, startTransition] = useTransition();
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>('idle');

  const choose = async (next: ExperienceMode) => {
    if (saving || pending || next === current) return;
    setSaving(true);
    setSaveState('idle');
    const cookieSaved = persistExperienceCookie(next);
    let accountSaved = false;
    try {
      const result = await updateExperienceMode(next);
      accountSaved = result.ok;
    } catch {
      accountSaved = false;
    }
    setSaving(false);
    if (!accountSaved && !cookieSaved) {
      setSaveState('failed');
      return;
    }
    setCurrent(next);
    setSaveState(accountSaved ? 'saved' : 'saved-browser-only');
    startTransition(() => router.refresh());
  };

  if (variant === 'onboarding' && current !== null && saveState !== 'idle') {
    return (
      <div data-testid="experience-mode-form">
        <p className="flex min-h-12 flex-wrap items-center gap-x-2 text-base leading-7 text-gray-200" role="status">
          <span className="font-medium text-teal-200">
            {t('settings.experience.onboardingSaved', { level: t(`settings.experience.options.${current}`) })}
          </span>
          <span className="text-gray-400">{t('settings.experience.changeLater')}</span>
        </p>
        {saveState === 'saved-browser-only' ? (
          <p className="mt-1 text-base leading-7 text-gray-400" role="status">{t('settings.experience.savedBrowserOnly')}</p>
        ) : null}
      </div>
    );
  }

  const busy = saving || pending;
  return (
    <div data-testid="experience-mode-form" className="min-w-0">
      {variant === 'onboarding' ? (
        <>
          <p className="text-base font-semibold leading-7 text-gray-100">{t('settings.experience.onboardingTitle')}</p>
          <p className="mt-1 text-base leading-7 text-gray-300">{t('settings.experience.onboardingBody')}</p>
        </>
      ) : null}
      <div
        className="mt-3 flex min-w-0 flex-col gap-2 sm:flex-row sm:flex-wrap"
        role="group"
        aria-label={t('settings.experience.title')}
      >
        {EXPERIENCE_MODES.map((mode) => (
          <button
            key={mode}
            type="button"
            disabled={busy}
            aria-pressed={current === mode}
            onClick={() => void choose(mode)}
            className={current === mode
              ? 'min-h-12 w-full min-w-0 break-words rounded-lg border border-teal-400 bg-teal-400/10 px-4 py-3 text-left text-base font-medium text-teal-200 sm:w-auto sm:flex-1'
              : 'min-h-12 w-full min-w-0 break-words rounded-lg border border-gray-700 px-4 py-3 text-left text-base text-gray-200 hover:border-gray-500 sm:w-auto sm:flex-1'}
          >
            <span className="block font-medium">{t(`settings.experience.options.${mode}`)}</span>
            <span className="mt-0.5 block text-base font-normal leading-6 text-gray-400">
              {t(`settings.experience.hints.${mode}`)}
            </span>
          </button>
        ))}
      </div>
      <p className="mt-3 text-base leading-7 text-gray-400">{t('settings.experience.note')}</p>
      {saveState === 'failed' ? (
        <p role="alert" className="mt-2 text-base leading-7 text-gray-300">{t('settings.experience.failed')}</p>
      ) : null}
      {saveState === 'saved-browser-only' ? (
        <p className="mt-2 text-base leading-7 text-gray-300" role="status">{t('settings.experience.savedBrowserOnly')}</p>
      ) : null}
      {saveState === 'saved' ? (
        <p className="mt-2 text-base leading-7 text-teal-300" role="status">
          {busy ? t('settings.experience.applying') : t('settings.experience.saved')}
        </p>
      ) : null}
    </div>
  );
}
