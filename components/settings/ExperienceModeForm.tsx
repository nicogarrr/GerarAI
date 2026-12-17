'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { updateExperienceMode } from '@/lib/actions/experience-mode.actions';
import { useSetExperienceMode } from '@/components/ui/experience-mode';
import {
  EXPERIENCE_MODES,
  EXPERIENCE_MODE_COOKIE,
  parseExperienceModeChoice,
  type ExperienceMode,
} from '@/lib/ui/experience-mode';

function readCookieValue(name: string): string | null {
  try {
    const pair = document.cookie.split(';').map((v) => v.trim()).find((v) => v.startsWith(`${name}=`));
    return pair ? pair.slice(name.length + 1) : null;
  } catch { return null; }
}

function restoreCookie(name: string, previous: string | null): void {
  try {
    document.cookie = previous === null
      ? `${name}=; path=/; max-age=0; samesite=lax`
      : `${name}=${previous}; path=/; max-age=31536000; samesite=lax`;
  } catch { /* sin cookie que restaurar */ }
}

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
 *   elección queda hecha, el selector se retira dejando constancia y la
 *   guía se queda en pantalla (`/inicio?guia=1`) para seguir la ruta
 *   corta: guardar el nivel no expulsa al panel completo.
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
  accountChoice = null,
}: {
  /** Elección guardada (cuenta o cookie); null = todavía no ha elegido. */
  initial: string | null;
  variant?: 'settings' | 'onboarding';
  /**
   * Elección válida guardada EN LA CUENTA (null si no tiene). Importa cuando
   * falla el guardado en cuenta pero la cookie escribe: con una elección de
   * cuenta válida la cookie es inerte (resolveExperienceMode la descarta
   * siempre), así que marcar el nivel nuevo o decir «guardado en este
   * navegador» sería mentira. Solo con cuenta sin elección la cookie manda
   * de verdad en este navegador. En el onboarding no hay elección previa
   * (initial=null), así que el defecto null es el caso real allí.
   */
  accountChoice?: ExperienceMode | null;
}) {
  const t = useT();
  const router = useRouter();
  const setExperienceMode = useSetExperienceMode();
  const initialChoice = parseExperienceModeChoice(initial);
  const [current, setCurrent] = useState<ExperienceMode | null>(() => initialChoice);
  // El nivel marcado sigue al valor confirmado por el servidor (ajuste
  // durante el render, patrón oficial de React): sin esta resincronización
  // una respuesta refrescada (elección guardada en otro dispositivo, o el
  // refresh tras guardar aquí) actualizaba la cabecera pero el selector
  // montado seguía marcando el nivel viejo. El bloque va tras declarar
  // saveState/noticeFor porque también retira avisos invalidados.
  const [pending, startTransition] = useTransition();
  const [saving, setSaving] = useState(false);
  const [saveState, setSaveState] = useState<SaveState>('idle');
  // Nivel al que se refiere el aviso visible («guardado», «solo en este
  // navegador», «no se pudo»): sirve para retirarlo cuando el servidor
  // confirma otro nivel y el aviso ya no describe la realidad.
  const [noticeFor, setNoticeFor] = useState<ExperienceMode | null>(null);
  const [prevInitialChoice, setPrevInitialChoice] = useState(initialChoice);
  if (prevInitialChoice !== initialChoice) {
    setPrevInitialChoice(initialChoice);
    setCurrent(initialChoice);
    // Un valor confirmado por el servidor que no es el del aviso lo
    // invalida (p. ej. «solo en este navegador» cuando la cuenta ya
    // confirmó otro nivel): se retira en vez de dejarlo obsoleto.
    if (saveState !== 'idle' && noticeFor !== initialChoice) setSaveState('idle');
  }
  // «Solo en este navegador» deja de ser cierto en cuanto la cuenta tiene
  // una elección válida, aunque sea el MISMO nivel (caso: guardado local con
  // cuenta sin elección; refresh posterior confirma ese nivel en la cuenta).
  // Se retira el aviso; no se convierte en «guardado en tu cuenta», porque
  // no consta que fuera ESTA escritura la que quedó en la cuenta.
  if (saveState === 'saved-browser-only' && accountChoice !== null) setSaveState('idle');

  const choose = async (next: ExperienceMode) => {
    if (saving || pending || next === current) return;
    setSaving(true);
    setSaveState('idle');
    setNoticeFor(next);
    const previousCookie = readCookieValue(EXPERIENCE_MODE_COOKIE);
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
    if (!accountSaved && accountChoice !== null) {
      // La cookie quedó escrita pero es inerte: la elección válida de la
      // cuenta manda siempre al pintar, así que la app seguirá en
      // `accountChoice`. Se muestra el fallo tal cual (no se marca el nivel
      // nuevo ni se dice «guardado en este navegador», que sería falso).
      // Y se restaura la cookie anterior: dejar la nueva escrita la
      // resucitaría como elección si la cuenta se quedara sin la suya.
      restoreCookie(EXPERIENCE_MODE_COOKIE, previousCookie);
      setSaveState('failed');
      return;
    }
    setCurrent(next);
    // Cabecera y densidad de la app al momento, sin esperar al refresh.
    setExperienceMode(next);
    setSaveState(accountSaved ? 'saved' : 'saved-browser-only');
    startTransition(() => {
      // En la guía, quedarse en la guía: sin `?guia=1` el refresh haría
      // desaparecer «Empieza aquí» entero (con su ruta de tres pasos)
      // justo al completar el primer peldaño.
      if (variant === 'onboarding') router.replace('/inicio?guia=1');
      router.refresh();
    });
  };

  if (variant === 'onboarding' && current !== null && (saveState !== 'idle' || initialChoice !== null)) {
    return (
      <div data-testid="experience-mode-form">
        <p className="flex min-h-12 flex-wrap items-center gap-x-2 text-base leading-7 text-ink-emphasis" role="status">
          <span className="font-medium text-chrome-level">
            {t('settings.experience.onboardingSaved', { level: t(`settings.experience.options.${current}`) })}
          </span>
          <span className="text-foreground">{t('settings.experience.changeLater')}</span>
        </p>
        {saveState === 'saved-browser-only' ? (
          <p className="mt-1 text-base leading-7 text-foreground" role="status">{t('settings.experience.savedBrowserOnly')}</p>
        ) : null}
      </div>
    );
  }

  const busy = saving || pending;
  return (
    <div data-testid="experience-mode-form" className="min-w-0">
      {variant === 'onboarding' ? (
        <>
          <p className="text-base font-semibold leading-7 text-ink-heading">{t('settings.experience.onboardingTitle')}</p>
          <p className="mt-1 text-base leading-6 text-chrome-ink">{t('settings.experience.onboardingBody')}</p>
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
              ? 'min-h-12 w-full min-w-0 break-words rounded-lg border border-nav-active bg-nav-active/10 px-4 py-3 text-left text-base font-medium text-chrome-level sm:w-auto sm:flex-1'
              : 'min-h-12 w-full min-w-0 break-words rounded-lg border border-choice-border px-4 py-3 text-left text-base text-ink-emphasis hover:border-muted-foreground sm:w-auto sm:flex-1'}
          >
            <span className="block font-medium">{t(`settings.experience.options.${mode}`)}</span>
            <span className="mt-0.5 block text-base font-normal leading-6 text-chrome-ink">
              {t(`settings.experience.hints.${mode}`)}
            </span>
          </button>
        ))}
      </div>
      {variant === 'settings' ? (
        <p className="mt-3 text-base leading-7 text-foreground">{t('settings.experience.note')}</p>
      ) : null}
      {saveState === 'failed' ? (
        <p role="alert" className="mt-2 text-base leading-7 text-chrome-ink">{t('settings.experience.failed')}</p>
      ) : null}
      {saveState === 'saved-browser-only' ? (
        <p className="mt-2 text-base leading-7 text-chrome-ink" role="status">{t('settings.experience.savedBrowserOnly')}</p>
      ) : null}
      {saveState === 'saved' ? (
        <p className="mt-2 text-base leading-7 text-accent-ink" role="status">
          {busy ? t('settings.experience.applying') : t('settings.experience.saved')}
        </p>
      ) : null}
    </div>
  );
}
