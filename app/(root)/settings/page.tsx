import { getT, getFormat } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';
import type { Metadata } from 'next';
import Link from 'next/link';
import { getDcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import { getIBKRConnection } from '@/lib/actions/ibkr-settings.actions';
import { getLlmUsage } from '@/lib/actions/llm-settings.actions';
import { getTaxDeclarant } from '@/lib/actions/taxes.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsLegacyHashRedirect from '@/components/settings/SettingsLegacyHashRedirect';
import HubRetry from '@/components/settings/HubRetry';
import AccessibilityForm from '@/components/settings/AccessibilityForm';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { AppVersion, hasAppVersion } from '@/components/layout/AppVersion';
import { dcaActiveValuesText } from '@/lib/settings/dca-active-values';
import { ibkrSyncStatus } from '@/lib/settings/ibkr-sync-status';
import { llmQuotaAlert } from '@/lib/settings/llm-quota-status';
import type { TranslateFn } from '@/lib/i18n/translate';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.title') };
}

type HubStatus = { text: string; tone: 'plain' | 'warn' } | null;

function HubCard({ href, title, description, status }: {
  href: string;
  title: string;
  description: string;
  status: HubStatus;
}) {
  return (
    <Link
      href={href}
      className="group flex min-h-12 flex-col rounded-2xl border border-theme-separator/70 bg-surface-1/80 p-4 transition-colors hover:border-accent-border/50 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-nav-active sm:p-6"
    >
      <span className="flex items-center justify-between gap-3 text-lg font-semibold text-ink-heading">{title}<span aria-hidden="true" className="text-xl leading-none text-muted-foreground transition-colors group-hover:text-accent-ink">›</span></span>
      <span className="mt-1.5 block text-base leading-snug text-foreground sm:mt-2 sm:leading-relaxed">{description}</span>
      {status ? (
        <span className={`mt-3 block text-base font-medium ${status.tone === 'warn' ? 'font-semibold text-ink-maximum' : 'text-ink-emphasis'}`}>
          {status.text}
        </span>
      ) : null}
    </Link>
  );
}

/**
 * Índice de Ajustes: antes era una página infinita de ~185 controles con 8
 * anclas; ahora cada ajuste vive en su propia página y aquí solo se ve el
 * estado real de cada integración.
 */
export default async function SettingsPage() {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
  const t: TranslateFn = await getT();
  const fmt = await getFormat();
  // Techo de 10 s por lectura (lib/settings/with-timeout): sin él, cada
  // lectura podía tardar hasta ~24 s (15 s + reintento automático) y el
  // índice se quedaba ~30 s en blanco para acabar en «No disponible».
  const [declarant, llmUsage, ibkr, dca] = await Promise.all([
    withSettingsTimeout(getTaxDeclarant().catch(() => null)),
    withSettingsTimeout(getLlmUsage().catch(() => null)),
    withSettingsTimeout(getIBKRConnection().catch(() => null)),
    withSettingsTimeout(getDcaAlertSettings().catch(() => null)),
  ]);
  const unavailable: HubStatus = { text: t('settings.unavailable'), tone: 'plain' };

  const ibkrSync = ibkrSyncStatus(ibkr);
  const ibkrDate = ibkr?.last_success_at
    ? fmt.formatUserDateTime(ibkr.last_success_at, { day: 'numeric', month: 'short', year: 'numeric' })
    : null;
  const ibkrStatus: HubStatus = ibkr === null
    ? unavailable
    : ibkrSync.kind === 'not-connected'
      ? { text: t('settings.pages.connections.ibkrNotConnected'), tone: 'plain' }
      : ibkrSync.kind === 'never'
        ? { text: t('settings.pages.connections.neverSynced'), tone: 'warn' }
        : ibkrSync.kind === 'stale' && ibkrDate
          ? { text: t('settings.pages.connections.stale', { days: ibkrSync.days, date: ibkrDate }), tone: 'warn' }
          : ibkrDate
            ? {
              text: t('settings.ibkr.lastSync', {
                date: ibkrDate,
                statement: ibkr?.statement_date
                  ? fmt.formatUserDateTime(ibkr.statement_date, { day: 'numeric', month: 'short', year: 'numeric' })
                  : t('settings.ibkr.noDate'),
              }),
              tone: 'plain',
            }
            : null;

  const dcaStatus: HubStatus = dca === null ? unavailable : { text: dcaActiveValuesText(dca, t), tone: 'plain' };

  const quotaAlert = llmQuotaAlert(llmUsage);
  const aiStatus: HubStatus = llmUsage === null
    ? unavailable
    : llmUsage.source === 'tenant'
      ? { text: t('settings.llm.usage.tenant'), tone: 'plain' }
      : quotaAlert?.kind === 'exhausted'
        ? {
          text: quotaAlert.until
            ? t('settings.pages.ai.quotaExhausted', { label: quotaAlert.label, date: fmt.formatUserDateTime(quotaAlert.until, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) })
            : t('settings.pages.ai.quotaExhaustedNoDate', { label: quotaAlert.label }),
          tone: 'warn',
        }
        : quotaAlert?.kind === 'almost'
          ? { text: t('settings.pages.ai.quotaAlmostOut', { label: quotaAlert.label, percent: quotaAlert.percent }), tone: 'warn' }
          : null;

  const taxStatus: HubStatus = declarant === null
    ? unavailable
    : declarant.nif
      ? { text: t('settings.tax.saved'), tone: 'plain' }
      : { text: t('settings.hub.taxMissing'), tone: 'plain' };

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-5xl flex-col gap-4 pb-10 sm:gap-6">
      <SettingsLegacyHashRedirect />
      <h1 className="flex items-center gap-1 text-3xl font-bold tracking-tight text-ink-heading sm:text-4xl">{t('settings.title')}<InfoTip label={t('settings.title')}><p>{t('settings.hub.intro')}</p></InfoTip></h1>
      {/* Sin SettingsNav aquí: las tarjetas de abajo YA son la navegación;
          las pastillas la duplicaban destino por destino. Las subpáginas
          conservan su nav. Seguridad y Ayuda también tienen tarjeta: quien
          busca «contraseña», «exportar/borrar mis datos» o «ayuda» entra
          por Ajustes, no adivinando /security o /help. */}
      <div className="grid gap-3 sm:grid-cols-2 sm:gap-5">
      <HubCard
        href="/settings/perfil"
        title={t('settings.pages.profile.title')}
        description={t('settings.pages.profile.description')}
        status={null}
      />
      <HubCard
        href="/settings/conexiones"
        title={t('settings.pages.connections.title')}
        description={t('settings.pages.connections.description')}
        status={ibkrStatus}
      />
      <HubCard
        href="/settings/dca-alertas"
        title={t('settings.pages.dcaAlerts.title')}
        description={t('settings.pages.dcaAlerts.description')}
        status={dcaStatus}
      />
      <HubCard
        href="/settings/ia"
        title={t('settings.pages.ai.title')}
        description={t('settings.pages.ai.description')}
        status={aiStatus}
      />
      <HubCard
        href="/settings/fiscalidad"
        title={t('settings.pages.tax.title')}
        description={t('settings.pages.tax.description')}
        status={taxStatus}
      />
      <HubCard
        href="/security"
        title={t('settings.pages.security.title')}
        description={t('settings.pages.security.description')}
        status={null}
      />
      <HubCard
        href="/help"
        title={t('settings.pages.help.title')}
        description={t('settings.pages.help.description')}
        status={null}
      />
      {declarant === null || llmUsage === null || ibkr === null || dca === null ? <HubRetry /> : null}
      </div>
      {/* Lectura y botones, visible sin entrar en ninguna subpágina: quien
          necesita la letra más grande no debe cazarla dentro de Perfil. */}
      <section aria-labelledby="settings-accessibility" className="rounded-2xl border border-theme-separator/70 bg-surface-1/80 p-4 sm:p-6">
        {/* Una sola (i): descripcion y pistas de cada grupo viven ahi, no
            como parrafos entre los controles (ruido en movil). */}
        <h2 id="settings-accessibility" className="flex items-center gap-1 text-lg font-semibold text-ink-heading">
          {t('shell.accessibility.title')}
          <InfoTip label={t('shell.accessibility.title')}>
            <p>{t('shell.accessibility.description')}</p>
            <p>{t('shell.accessibility.contrastHint')}</p>
            <p>{t('shell.accessibility.motionHint')}</p>
            <p>{t('shell.accessibility.touchHint')}</p>
          </InfoTip>
        </h2>
        <div className="mt-4">
          <AccessibilityForm />
        </div>
      </section>
      {hasAppVersion() ? (
        <p className="text-center text-base text-foreground">
          GerarAI
          <AppVersion />
        </p>
      ) : null}
    </main>
  );
}
