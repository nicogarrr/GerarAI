import Link from 'next/link';
import type { Metadata } from 'next';
import AuthenticatedLayout from './(root)/layout';
import { headers } from 'next/headers';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { isPublicCompanyNotFound } from '@/lib/public/public-companies';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { GerarAIWordmark } from '@/components/GerarAIWordmark';
import NotFoundContent from '@/components/errors/NotFoundContent';
import { getT } from '@/lib/i18n/server';
import { i18nPageTitle } from '@/lib/i18n/metadata';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageTitle('errors.notFound.metaTitle');
}

/**
 * Next renderiza este 404 raíz de forma anticipada dentro de la respuesta de
 * TODAS las páginas (es el límite notFound del layout raíz), no solo cuando la
 * ruta no existe. Sin Cookie no hay sesión que leer: consultar Mongo aquí hacía
 * que `/`, `/sign-in` y `/metodologia` no terminaran de enviarse hasta que la
 * conexión a la base de datos fallaba (30 s con Mongo caído) y añadía una
 * lectura de sesión a cada visita anónima. El bypass de e2e conserva su
 * usuario sintético sin cookie.
 */
async function resolveNotFoundAuthenticated(): Promise<boolean> {
  const requestHeaders = await headers();
  const requestedPath = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
  // Una ficha inexistente sigue siendo pública, también con sesión iniciada.
  if (isPublicCompanyNotFound(requestedPath)) return false;
  const browserTestBypass =
    process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production' && process.env.APP_ENV === 'test';
  const readUser = () => requireAuthenticatedUser().then(() => true, () => false /* Public 404 stays public. */);
  if (browserTestBypass) return readUser();
  return (await readSessionWhenCookies(requestHeaders, readUser)) ?? false;
}

export default async function NotFound() {
  const authenticated = await resolveNotFoundAuthenticated();
  if (authenticated) return <AuthenticatedLayout><NotFoundContent /></AuthenticatedLayout>;
  const t = await getT();
  return <div className="min-h-dvh text-gray-300">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-800 px-4 py-3">
      <Link href="/" className="inline-flex min-h-11 items-center" aria-label={t('errors.notFound.wordmarkAria')}><GerarAIWordmark /></Link>
      <nav aria-label={t('errors.notFound.navAria')} className="flex flex-wrap gap-4">
        <Link className="inline-flex min-h-11 items-center" href="/">{t('errors.notFound.navHome')}</Link>
        <Link className="inline-flex min-h-11 items-center" href="/metodologia">{t('errors.notFound.navMethodology')}</Link>
        <Link className="inline-flex min-h-11 items-center" href="/help">{t('errors.notFound.navHelp')}</Link>
      </nav>
    </header>
    <NotFoundContent />
  </div>;
}
