'use client';

import { useEffect, useRef } from 'react';

import { updateExperienceMode } from '@/lib/actions/experience-mode.actions';
import { updateTextSize } from '@/lib/actions/text-size.actions';
import type { ExperienceMode } from '@/lib/ui/experience-mode';
import type { TextSize } from '@/lib/ui/text-size';

/**
 * Persiste en la cuenta el nivel y la letra elegidos sin cuenta.
 *
 * El layout de la app lo monta solo cuando la cuenta no tiene elección
 * propia y la cookie de este navegador sí (inheritedReadingPrefs): es
 * el caso de quien eligió Simple o letra grande en la portada y luego
 * se registró. Sin esto la elección valdría solo en este navegador y
 * se perdería al entrar desde otro dispositivo.
 *
 * Una sola vez por montaje: si el guardado falla, la cookie sigue
 * mandando al pintar en este navegador y no se reintenta en bucle; el
 * selector de Ajustes > Perfil sigue disponible. Al guardar, las
 * acciones revalidan el layout y este componente deja de montarse
 * porque la cuenta ya tiene elección.
 */
export default function InheritReadingPrefs({
  mode,
  textSize,
}: {
  mode: ExperienceMode | null;
  textSize: TextSize | null;
}) {
  const attempted = useRef(false);
  useEffect(() => {
    if (attempted.current) return;
    attempted.current = true;
    if (mode) void updateExperienceMode(mode).catch(() => undefined);
    if (textSize) void updateTextSize(textSize).catch(() => undefined);
  }, [mode, textSize]);
  return null;
}
