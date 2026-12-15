import type { Metadata } from 'next';
import Link from 'next/link';

import { getT } from '@/lib/i18n/server';

export const metadata: Metadata = {
  robots: { index: false, follow: false },
  referrer: 'no-referrer',
};

export default async function SharedListNotFound() {
  const t = await getT();
  return (
    <main id="content" className="container max-w-3xl py-8 sm:py-12">
      <h1 className="text-2xl font-bold text-gray-100">{t('research.sharedLists.publicTitle')}</h1>
      <p className="mt-3 text-sm text-gray-300">{t('research.sharedLists.notFound')}</p>
      <Link href="/" className="mt-5 inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4">
        {t('errors.notFound.backHome')}
      </Link>
    </main>
  );
}
