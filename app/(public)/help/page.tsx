import { Metadata } from 'next';
import { headers } from 'next/headers';
import HelpTabs from '@/components/help/HelpTabs';
import { SUPPORT_EMAIL_DISPLAY } from '@/lib/config/support-contact';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';
import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { getAuth } from '@/lib/better-auth/auth';

export async function generateMetadata(): Promise<Metadata> {
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  // Página pública: el centro de ayuda se lee sin iniciar sesión, aunque los
  // módulos que documenta (research, cartera, ProPicks) sí exijan cuenta.
  return publicPageMetadata({
    title: t('landing.help.metaTitle'),
    description: t('landing.help.metaDescription'),
    path: '/help',
    locale,
  });
}

// Forzar renderizado dinámico
export const dynamic = 'force-dynamic';

export default async function HelpPage() {
  // Misma detección que el shell público: con sesión, Ayuda no debe tratar
  // la visita como anónima (el aviso «requieren iniciar sesión» contradecía
  // la sesión ya iniciada, móvil 2026-12-14). Sin cookie de sesión no se
  // paga la validación; si la base de datos falla, la ayuda se sigue
  // leyendo como pública.
  const browserTestBypass = process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production';
  let signedIn = false;
  if (!browserTestBypass) {
    const requestHeaders = await headers();
    const session = await readSessionWhenCookies(requestHeaders, async () => {
      const auth = await getAuth().catch(() => null);
      return auth ? auth.api.getSession({ headers: requestHeaders }).catch(() => null) : null;
    });
    signedIn = Boolean(session?.user);
  }
  return <HelpTabs signedIn={signedIn} supportEmailDisplay={SUPPORT_EMAIL_DISPLAY} />;
}
