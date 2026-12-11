import type { Metadata } from 'next';
import { redirect } from 'next/navigation';
import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: 'Screeners', description: t('screener.screens.metaDescription') };
}

export default async function ScreenersRedirectPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const query = await searchParams;
  const params = new URLSearchParams();
  params.set('tab', 'filtros');
  for (const key of ['left', 'operator', 'right', 'ranking', 'direction', 'pagina'] as const) {
    const value = query[key];
    for (const item of Array.isArray(value) ? value : [value]) {
      if (typeof item === 'string') params.append(key, item);
    }
  }
  redirect(`/screener?${params.toString()}`);
}
