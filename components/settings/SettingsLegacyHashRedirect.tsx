'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

/**
 * Enlaces antiguos a /settings#<sección> (menú del avatar, alertas, fiscalidad,
 * watchlist…): la página única ya no existe y cada ancla lleva a su página real.
 * Sin esto, un enlace guardado o un marcador caería en el índice sin contexto.
 */
const HASH_TO_PAGE: Record<string, string> = {
  idioma: '/settings/perfil',
  usuario: '/settings/perfil',
  divisa: '/settings/perfil',
  ibkr: '/settings/conexiones',
  telegram: '/settings/conexiones',
  dca: '/settings/dca-alertas',
  llm: '/settings/ia',
  fiscal: '/settings/fiscalidad',
};

export default function SettingsLegacyHashRedirect() {
  const router = useRouter();
  useEffect(() => {
    const target = HASH_TO_PAGE[window.location.hash.slice(1)];
    if (target) router.replace(target);
  }, [router]);
  return null;
}
