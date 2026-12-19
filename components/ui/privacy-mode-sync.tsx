'use client';

import { useEffect } from 'react';

import { initPrivacyMode } from '@/lib/privacy-mode';

/**
 * Aplica el modo privacidad guardado al montar el shell autenticado.
 * El interruptor vive solo en Ajustes > Perfil (PrivacyModeForm); sin
 * este sync, los importes se verían en el resto de pantallas aunque la
 * persona lo hubiera activado.
 */
export default function PrivacyModeSync() {
  useEffect(() => {
    initPrivacyMode();
  }, []);
  return null;
}
