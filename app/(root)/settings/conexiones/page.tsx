import { getT, getFormat } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getIBKRConnection } from '@/lib/actions/ibkr-settings.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsNav from '@/components/settings/SettingsNav';
import ConnectionShortcuts from '@/components/settings/ConnectionShortcuts';
import SectionRetry, { SettingsRetryScope } from '@/components/settings/SectionRetry';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { Panel } from '@/components/ui/panel';
import IBKRConnectionForm from '@/components/settings/IBKRConnectionForm';
import TelegramLinkPanel from '@/components/settings/TelegramLinkPanel';
import DeliveryChannelsPanel from '@/components/alerts/DeliveryChannelsPanel';
import SessionBriefingsToggle from '@/components/alerts/SessionBriefingsToggle';
import DataSourcesHealthPanel from '@/components/settings/DataSourcesHealthPanel';
import ApiKeysForm from '@/components/settings/ApiKeysForm';
import DataProvidersForm from '@/components/settings/DataProvidersForm';
import { getDataProviders } from '@/lib/actions/data-providers.actions';
import { ibkrSyncStatus } from '@/lib/settings/ibkr-sync-status';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.pages.connections.title') };
}

const targetClass = 'scroll-mt-(--connections-shortcuts-h) [&_:focus-visible]:scroll-mt-(--connections-shortcuts-h) target:border-nav-active/60 focus-visible:outline-2 focus-visible:outline-accent-ink';

export default async function SettingsConnectionsPage() {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
  const t = await getT();
  const fmt = await getFormat();
  // Techo de 10 s (lib/settings/with-timeout): sin él la lectura podía
  // tardar hasta ~24 s (15 s + reintento automático) antes de pintar el
  // SectionRetry; el estado de Telegram ya tiene su propio timeout de 15 s
  // en el cliente (TelegramLinkPanel).
  const [ibkr, dataProviders] = await Promise.all([
    withSettingsTimeout(getIBKRConnection().catch(() => null)),
    withSettingsTimeout(getDataProviders().catch(() => null)),
  ]);
  const sync = ibkrSyncStatus(ibkr);
  // La fecha se pinta en zona Europe/Madrid (formatUserDateTime): la misma
  // cadena en servidor y cliente, sin el desfase UTC que tenía antes.
  const lastSyncDate = ibkr?.last_success_at
    ? fmt.formatUserDateTime(ibkr.last_success_at, { day: 'numeric', month: 'short', year: 'numeric' })
    : null;

  const content = (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5 [--connections-shortcuts-h:8rem] sm:[--connections-shortcuts-h:3.5rem]">
      <h1 className="text-3xl font-bold tracking-tight text-ink-heading">{t('settings.pages.connections.title')}</h1>
      <SettingsNav />
      <ConnectionShortcuts />
      <Panel id="ibkr" tabIndex={-1} aria-label={t('settings.ibkr.title')} title={t('settings.ibkr.title')} className={targetClass}>
        {sync.kind === 'stale' && lastSyncDate ? (
          <p role="alert" className="mb-4 rounded-lg border border-chrome-search-border/50 bg-surface-2/20 p-4 text-base text-ink-emphasis">
            {t('settings.pages.connections.stale', { days: sync.days, date: lastSyncDate })}
          </p>
        ) : null}
        {sync.kind === 'never' ? (
          <p role="alert" className="mb-4 rounded-lg border border-chrome-search-border/50 bg-surface-2/20 p-4 text-base text-chrome-ink">
            {t('settings.pages.connections.neverSynced')}
          </p>
        ) : null}
        {ibkr ? <IBKRConnectionForm initial={ibkr} /> : <SectionRetry />}
      </Panel>
      <Panel id="telegram" tabIndex={-1} aria-label={t('settings.telegram.title')} title={t('settings.telegram.title')} className={targetClass}>
        <TelegramLinkPanel />
      </Panel>
      {/* Canales de entrega de alertas (correo/Telegram/push) y resúmenes
          de sesión: detalle y controles aquí, en Ajustes; /alerts solo
          enlaza a esta sección y no anuncia canales sin conectar. */}
      <div className="flex flex-col gap-5">
        <SessionBriefingsToggle />
        <DeliveryChannelsPanel />
      </div>
      <Panel id="api" tabIndex={-1} aria-label={t('settings.apiKeys.title')} title={t('settings.apiKeys.title')} className={targetClass}>
        <ApiKeysForm />
      </Panel>
      <Panel
        id="fuentes"
        tabIndex={-1}
        aria-label={t('settings.dataProviders.title')}
        title={t('settings.dataProviders.title')}
        description={(
          <>
            <p>{t('settings.dataProviders.description')}</p>
            <p>{t('settings.dataProviders.importHint')}</p>
          </>
        )}
        className={targetClass}
      >
        {dataProviders ? <DataProvidersForm initial={dataProviders.providers} /> : <SectionRetry />}
      </Panel>
      <Panel id="salud-fuentes" tabIndex={-1} aria-label={t('settings.sourcesHealth.title')} title={t('settings.sourcesHealth.title')} className={targetClass}>
        <DataSourcesHealthPanel />
      </Panel>
    </main>
  );
  return <SettingsRetryScope>{content}</SettingsRetryScope>;
}
