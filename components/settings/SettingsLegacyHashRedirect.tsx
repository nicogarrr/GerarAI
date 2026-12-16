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
  ibkr: '/settings/conexiones#ibkr',
  telegram: '/settings/conexiones#telegram',
  dca: '/settings/dca-alertas',
  llm: '/settings/ia',
  fiscal: '/settings/fiscalidad',
  nivel: '/settings/perfil#nivel',
  letra: '/settings/perfil#letra',
  username: '/settings/perfil#username',
  'perfil-inversor': '/settings/perfil#perfil-inversor',
  api: '/settings/conexiones#api',
  fuentes: '/settings/conexiones#fuentes',
  'fuentes-personales': '/settings/conexiones#fuentes',
  'salud-fuentes': '/settings/conexiones#salud-fuentes',
  seguridad: '/security',
  ayuda: '/help',
};

export default function SettingsLegacyHashRedirect() {
  const router = useRouter();
  useEffect(() => {
    const redirect = () => {
      const hash = window.location.hash.slice(1);
      if (Object.hasOwn(HASH_TO_PAGE, hash)) router.replace(HASH_TO_PAGE[hash]);
    };
    redirect();
    window.addEventListener('hashchange', redirect);
    return () => window.removeEventListener('hashchange', redirect);
  }, [router]);
  return null;
}
