import { getT } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getDcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsNav from '@/components/settings/SettingsNav';
import SectionRetry from '@/components/settings/SectionRetry';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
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
  // Techo de 10 s (lib/settings/with-timeout): sin él la lectura podía
  // tardar hasta ~24 s (15 s + reintento automático) antes de pintar el
  // SectionRetry.
  const dca = await withSettingsTimeout(getDcaAlertSettings().catch(() => null));

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      {/* El titulo visible es el del Panel (con su (i)); el h1 queda para
          lector de pantalla sin duplicar el mismo texto en pantalla. */}
      <h1 className="sr-only">{t('settings.pages.dcaAlerts.title')}</h1>
      <SettingsNav />
      <Panel
        title={t('settings.dca.title')}
        description={(
          <>
            <p>{t('settings.dca.intro')}</p>
            <p>{t('settings.dca.noScheduler')}</p>
            <p>{t('settings.dca.defaultModeHint')}</p>
            <p>{t('settings.dca.rule')}</p>
            <p>{t('settings.dca.trims')}</p>
          </>
        )}
      >
        {dca ? <DcaAlertsForm initial={dca} /> : <SectionRetry />}
      </Panel>
    </main>
  );
}
