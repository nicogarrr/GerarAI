import { getT } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getDcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsNav from '@/components/settings/SettingsNav';
import SectionRetry from '@/components/settings/SectionRetry';
import { Panel } from '@/components/ui/panel';
import DcaAlertsForm from '@/components/settings/DcaAlertsForm';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.pages.dcaAlerts.title') };
}

export default async function SettingsDcaAlertsPage() {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
  const t = await getT();
  const dca = await getDcaAlertSettings().catch(() => null);

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <h1 className="text-3xl font-bold tracking-tight text-gray-100">{t('settings.pages.dcaAlerts.title')}</h1>
      <SettingsNav />
      <Panel title={t('settings.dca.title')}>
        {dca ? <DcaAlertsForm initial={dca} /> : <SectionRetry />}
      </Panel>
    </main>
  );
}
