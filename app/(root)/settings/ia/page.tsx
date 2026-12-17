import { getT, getFormat } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getLlmSettings, getLlmUsage } from '@/lib/actions/llm-settings.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import SettingsNav from '@/components/settings/SettingsNav';
import SectionRetry from '@/components/settings/SectionRetry';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { Panel } from '@/components/ui/panel';
import BrainChatModelForm from '@/components/settings/BrainChatModelForm';
import LlmSettingsForm from '@/components/settings/LlmSettingsForm';
import LlmUsagePanel from '@/components/settings/LlmUsagePanel';
import { llmQuotaAlert } from '@/lib/settings/llm-quota-status';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.pages.ai.title') };
}

export default async function SettingsAiPage({ searchParams }: { searchParams: Promise<{ openrouter?: string | string[] }> }) {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
  const openrouter = (await searchParams).openrouter;
  const t = await getT();
  const fmt = await getFormat();
  // Techo de 10 s por lectura (lib/settings/with-timeout): sin él cada
  // lectura podía tardar hasta ~24 s (15 s + reintento automático) antes
  // de pintar el SectionRetry.
  const [llm, llmUsage] = await Promise.all([
    withSettingsTimeout(getLlmSettings().catch(() => null)),
    withSettingsTimeout(getLlmUsage().catch(() => null)),
  ]);
  // La cuota de la plataforma, en lenguaje claro y arriba: el panel detallado
  // ya la muestra por pata, pero «Sesión 9/10» y «cuota agotada» no se
  // entendían sin leerlo entero.
  const alert = llmQuotaAlert(llmUsage);

  // /llm describe la configuración guardada (puede ser BYOK). /llm/usage
  // describe las rutas del proceso que responde; no son intercambiables.
  const platform = llmUsage?.source === 'platform' ? llmUsage : null;
  const geminiOnly = platform
    ? platform.legs.length === 1 && platform.legs[0]?.id === 'gemini'
    : !llmUsage && llm?.source === 'platform' && llm.provider === 'gemini';
  const tenantActive = llmUsage?.source === 'tenant' && llm?.source === 'tenant'
    && llm.status === 'tenant' && llm.configured && llm.enabled;
  const storedOnly = llm?.source === 'tenant' && geminiOnly;
  const canManage = Boolean(llm && (!geminiOnly || storedOnly));
  const usableLeg = platform?.legs.find((leg) =>
    leg.active && leg.state === 'ok' && leg.model?.trim()
      && llmQuotaAlert({ ...platform, legs: [leg] })?.kind !== 'exhausted');
  // No prometer disponibilidad si faltan datos ni presentar el modelo de
  // análisis configurado como si fuera el de chat.
  const chatRoute = tenantActive ? llm?.model
    : llm?.source === 'platform' && (!llm.configured || !llm.enabled)
      ? null
      : usableLeg?.model ?? null;

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <h1 className="text-3xl font-bold tracking-tight text-ink-heading">{t('settings.pages.ai.title')}</h1>
      <SettingsNav />
      {openrouter === 'ok' ? (
        <p role="status" className="rounded-lg border border-teal-800/50 appearance-light:border-accent-border bg-teal-950/30 appearance-light:bg-accent p-4 text-base text-ink-emphasis">
          {tenantActive && llm?.provider === 'openrouter'
            ? t('settings.llm.openrouterConnected')
            : t('settings.llm.openrouterActiveUnconfirmed')}
        </p>
      ) : openrouter === 'error' ? (
        <p role="alert" className="rounded-lg border border-chrome-search-border/50 bg-surface-2/20 p-4 text-base text-chrome-ink">
          {t('settings.llm.openrouterConnectFailed')}
        </p>
      ) : null}
      {alert?.kind === 'exhausted' ? (
        <p role="alert" className="rounded-lg border border-chrome-search-border/50 bg-surface-2/20 p-4 text-base text-chrome-ink">
          {alert.until
            ? t('settings.pages.ai.quotaExhausted', { label: alert.label, date: fmt.formatUserDateTime(alert.until, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) })
            : t('settings.pages.ai.quotaExhaustedNoDate', { label: alert.label })}
        </p>
      ) : null}
      {alert?.kind === 'almost' ? (
        <p role="status" className="rounded-lg border border-chrome-search-border/50 bg-surface-2/20 p-4 text-base text-chrome-ink">
          {t('settings.pages.ai.quotaAlmostOut', { label: alert.label, percent: alert.percent })}
        </p>
      ) : null}
      <Panel
        title={t('settings.llm.title')}
        description={geminiOnly ? undefined : tenantActive ? t('settings.llm.descriptionTenant') : t('settings.llm.descriptionPlatform')}
      >
        {/* El formulario técnico (URL editable, modelo en texto libre,
            «Razonamiento: Alto» sin definir) vivía abierto bajo la cuota:
            en vivo se leían tres estados que no cuadraban y el formulario
            parecía la página. Ahora es una sección avanzada colapsada; la
            cuota sigue arriba en una sola línea (llmQuotaAlert). */}
        {llm && canManage ? (
          <details id="llm-config" className="rounded-lg border border-surface-2 appearance-light:border-border p-4" open={openrouter === 'ok'}>
            <summary className="flex min-h-11 cursor-pointer items-center py-2 text-base font-medium text-ink-emphasis">
              {t('settings.pages.ai.advancedTitle')}
            </summary>
            {!storedOnly ? <p className="mb-3 text-base leading-snug text-ink-secondary">{t('settings.pages.ai.advancedHint')}</p> : null}
            <div id="llm"><LlmSettingsForm initial={llm} storedOnly={storedOnly} /></div>
          </details>
        ) : null}
        {!llm || !llmUsage ? <SectionRetry /> : null}
        {llmUsage && (platform || tenantActive) ? <div className="mt-4"><LlmUsagePanel usage={llmUsage} /></div> : null}
        <div className="mt-4 border-t border-surface-2 appearance-light:border-border pt-4">
          <BrainChatModelForm serverModel={chatRoute} llmAvailable={llm !== null} canManage={canManage} />
        </div>
      </Panel>
    </main>
  );
}
