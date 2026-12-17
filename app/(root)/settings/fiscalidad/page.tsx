import { getT } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getTaxDeclarant } from '@/lib/actions/taxes.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsNav from '@/components/settings/SettingsNav';
import SectionRetry from '@/components/settings/SectionRetry';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { Panel } from '@/components/ui/panel';
import TaxDeclarantForm from '@/components/settings/TaxDeclarantForm';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.pages.tax.title') };
}

export default async function SettingsTaxPage() {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
  const t = await getT();
  // Techo de 10 s (lib/settings/with-timeout): sin él la lectura podía
  // tardar hasta ~24 s (15 s + reintento automático) antes de pintar el
  // SectionRetry.
  const declarant = await withSettingsTimeout(getTaxDeclarant().catch(() => null));

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <h1 className="text-3xl font-bold tracking-tight text-ink-heading">{t('settings.pages.tax.title')}</h1>
      <SettingsNav />
      <Panel title={t('settings.tax.title')} description={t('settings.tax.description')}>
        {declarant ? <TaxDeclarantForm initial={declarant} /> : <SectionRetry />}
      </Panel>
    </main>
  );
}
