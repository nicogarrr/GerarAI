'use client';

import { createContext, useCallback, useContext, useState, type ReactNode } from 'react';
import Link from 'next/link';

import { useT } from '@/lib/i18n/client';
import type { ExperienceMode } from '@/lib/ui/experience-mode';

/**
 * Nivel de detalle en cliente (Simple/Intermedio/Experto). Lo monta el
 * layout raíz con el valor resuelto en el servidor desde la cookie de
 * este navegador (sin elección, Simple), así también las páginas
 * públicas y de auth pintan el nivel elegido desde el primer render
 * (sin parpadeo ni salto de contenido). Dentro de la app, el layout
 * autenticado anida otro provider con cuenta > cookie > Simple y ese
 * es el nivel que se ve y se marca. Sin ningún provider (tests que no
 * lo montan) el defecto del contexto sigue siendo «avanzado».
 */
const ExperienceModeContext = createContext<ExperienceMode>('avanzado');
const SetExperienceModeContext = createContext<(mode: ExperienceMode) => void>(() => {});

export function ExperienceModeProvider({
  mode,
  children,
}: {
  mode: ExperienceMode;
  children: ReactNode;
}) {
  // Estado vivo, no solo la prop del layout: al guardar un nivel en
  // Perfil la cabecera (y la densidad de toda la app) se sincroniza en
  // el acto vía setExperienceMode, sin depender de que router.refresh()
  // re-resuelva la sesión/layout —antes la cabecera seguía enseñando el
  // nivel anterior tras guardar el nuevo—. La prop del servidor sigue
  // mandando cuando cambia (navegación/recarga con otro nivel guardado).
  const [current, setCurrent] = useState<ExperienceMode>(mode);
  const [serverMode, setServerMode] = useState<ExperienceMode>(mode);
  if (mode !== serverMode) {
    setServerMode(mode);
    setCurrent(mode);
  }
  const setExperienceMode = useCallback((next: ExperienceMode) => setCurrent(next), []);
  return (
    <SetExperienceModeContext.Provider value={setExperienceMode}>
      <ExperienceModeContext.Provider value={current}>{children}</ExperienceModeContext.Provider>
    </SetExperienceModeContext.Provider>
  );
}

export function useExperienceMode(): ExperienceMode {
  return useContext(ExperienceModeContext);
}

/** Actualiza el nivel efectivo en cliente tras guardarlo (cuenta/cookie). */
export function useSetExperienceMode(): (mode: ExperienceMode) => void {
  return useContext(SetExperienceModeContext);
}

/**
 * Nivel en cabecera: lee el contexto vivo, así coincide siempre con el
 * nivel guardado/elegido y no con la prop que el layout pintó al cargar.
 */
export function HeaderExperienceLevel() {
  const t = useT();
  const mode = useExperienceMode();
  return (
    <Link href="/settings/perfil#nivel" data-testid="header-experience-level" aria-label={`${t('settings.experience.title')}: ${t(`settings.experience.options.${mode}`)}`} className="hidden min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-theme-separator/60 px-3 text-sm text-chrome-ink transition-colors hover:border-chrome-level-border/60 hover:text-chrome-level sm:inline-flex">
      <span className="hidden text-muted-foreground lg:inline">{t('settings.experience.title')}</span>{' '}
      <span className="font-semibold text-chrome-level">{t(`settings.experience.options.${mode}`)}</span>
    </Link>
  );
}

/**
 * Explicación en lenguaje llano: solo se pinta en Simple. En Intermedio
 * y Experto no ocupa sitio ni se repite en cada visita; el dato que
 * acompaña es el mismo en los tres niveles.
 */
/**
 * Detalle técnico por sección (P2.7): en principiante e intermedio va
 * plegado tras un resumen a un toque grande (48 px, pensado también
 * para quien usa poco el móvil; no se borra ni se esconde del DOM:
 * sigue accesible y buscable); en avanzado (experto) se pinta abierto.
 * Independiente del horizonte de inversión: solo manda el modo.
 */
export function AdvancedDetail({
  title,
  children,
  className = 'rounded-xl border border-gray-800 bg-surface-1 px-4 py-1',
}: {
  title: string;
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') {
    return <div className={className}>{children}</div>;
  }
  return (
    <details className={className}>
      <summary className="flex min-h-12 cursor-pointer list-none items-center gap-2 break-words py-2 text-base font-medium text-gray-200 [&::-webkit-details-marker]:hidden">
        {title}
      </summary>
      <div className="space-y-2 pb-3">{children}</div>
    </details>
  );
}

export function BeginnerNote({
  children,
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode !== 'principiante') return null;
  return <p className={className}>{children}</p>;
}

/**
 * Resumen llano progresivo, misma pantalla para los tres perfiles:
 * principiante e intermedio lo ven sin tocar nada; solo principiante
 * ve además el siguiente paso. En experto no ocupa sitio (el detalle
 * ya va abierto y la explicación básica no se repite).
 */
export function PlainSummary({
  children,
  nextStep,
  className = 'w-full min-w-0 break-words rounded-xl border border-gray-800 bg-surface-1 p-4 text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  nextStep?: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') return null;
  return (
    <div className={className}>
      <p>{children}</p>
      {mode === 'principiante' && nextStep ? (
        <p className="mt-2 font-medium text-teal-200">{nextStep}</p>
      ) : null}
    </div>
  );
}

/**
 * Siguiente paso concreto («pulsa Indexar ahora»): visible para Simple
 * e Intermedio junto a la acción, no enterrado en el detalle técnico
 * plegado. En Experto no ocupa sitio.
 */
export function NextStep({
  children,
  className = 'text-base leading-7 text-gray-300',
}: {
  children: ReactNode;
  className?: string;
}) {
  const mode = useExperienceMode();
  if (mode === 'avanzado') return null;
  return <p className={className}>{children}</p>;
}

/**
 * Acceso visible al nivel desde la propia pantalla (Inicio, ficha) solo en móvil:
 * desde sm la cabecera ya lo muestra y repetirlo era ruido duplicado.
 * dice el nivel efectivo y lleva a Ajustes > Perfil, donde el selector
 * lo muestra marcado. Objetivo táctil de 44 px.
 */
export function ExperienceLevelLink({ className = '' }: { className?: string }) {
  const mode = useExperienceMode();
  const t = useT();
  return (
    <Link
      href="/settings/perfil#nivel"
      data-testid="experience-level-link"
      data-experience-mode={mode}
      aria-label={`${t('settings.experience.title')}: ${t(`settings.experience.options.${mode}`)}`}
      className={`inline-flex min-h-11 sm:hidden min-w-11 shrink-0 items-center gap-1.5 rounded-lg border border-theme-separator/60 px-3 text-base text-ink-emphasis transition-colors hover:border-chrome-level-border/60 hover:text-chrome-level ${className}`}
    >
      <span className="text-muted-foreground">{t('settings.experience.title')}</span>
      <span className="font-semibold text-chrome-level">{t(`settings.experience.options.${mode}`)}</span>
    </Link>
  );
}
