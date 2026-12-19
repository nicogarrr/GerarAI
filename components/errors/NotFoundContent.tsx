import Link from 'next/link';
import { headers } from 'next/headers';

import NotFoundMarker from '@/components/errors/NotFoundMarker';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicNavHref } from '@/lib/public/navigation-locale';

export default async function NotFoundContent({ requestedPath }: { requestedPath?: string } = {}) {
  const [t, locale, path] = await Promise.all([
    getT(), getLocale(), requestedPath ?? headers().then(value => value.get(REQUESTED_PATH_HEADER) ?? ''),
  ]);
  const navHref = (href: string) => publicNavHref(href, locale, path);
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex min-h-[60vh] w-full max-w-2xl flex-col items-center justify-center gap-4 px-4 py-16 text-center">
      <NotFoundMarker />
      <p className="text-sm font-semibold tracking-widest text-teal-300 uppercase">Error 404</p>
      <h1 className="text-3xl font-bold text-gray-100">{t('errors.notFound.title')}</h1>
      <p className="max-w-md text-sm leading-6 text-gray-400">
        {t('errors.notFound.body')}
      </p>
      <div className="mt-2 flex flex-wrap items-center justify-center gap-3">
        {/* Un 404 puede llegar sin sesión: solo rutas públicas, nunca el panel
            privado (/inicio, /discover, /watchlist). */}
        <Link
          href={navHref('/')}
          className="inline-flex min-h-[44px] items-center justify-center rounded-lg bg-teal-400 px-5 text-sm font-semibold text-gray-950 transition-colors hover:bg-teal-300"
        >
          {t('errors.notFound.backHome')}
        </Link>
        <Link
          href={navHref('/metodologia')}
          className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-gray-700 px-5 text-sm text-gray-200 transition-colors hover:bg-gray-800"
        >
          {t('errors.notFound.methodology')}
        </Link>
        <Link
          href={navHref('/help')}
          className="inline-flex min-h-[44px] items-center justify-center rounded-lg border border-gray-700 px-5 text-sm text-gray-200 transition-colors hover:bg-gray-800"
        >
          {t('errors.notFound.help')}
        </Link>
      </div>
    </main>
  );
}
