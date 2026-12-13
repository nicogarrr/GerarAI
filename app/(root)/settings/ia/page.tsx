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

export default async function SettingsAiPage() {
  try {
    await requireAuthenticatedUser();
  } catch {
    return redirectToSignIn();
  }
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

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <h1 className="text-3xl font-bold tracking-tight text-gray-100">{t('settings.pages.ai.title')}</h1>
      <SettingsNav />
      {alert?.kind === 'exhausted' ? (
        <p role="alert" className="rounded-lg border border-amber-600/50 bg-amber-950/20 p-4 text-sm text-amber-200">
          {alert.until
            ? t('settings.pages.ai.quotaExhausted', { label: alert.label, date: fmt.formatUserDateTime(alert.until, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) })
            : t('settings.pages.ai.quotaExhaustedNoDate', { label: alert.label })}
        </p>
      ) : null}
      {alert?.kind === 'almost' ? (
        <p role="status" className="rounded-lg border border-amber-600/50 bg-amber-950/20 p-4 text-sm text-amber-200">
          {t('settings.pages.ai.quotaAlmostOut', { label: alert.label, percent: alert.percent })}
        </p>
      ) : null}
      <Panel
        title={t('settings.llm.title')}
        descriptionMode="inline"
        description={llm?.source === 'tenant' ? t('settings.llm.descriptionTenant') : t('settings.llm.descriptionPlatform')}
      >
        {/* El formulario técnico (URL editable, modelo en texto libre,
            «Razonamiento: Alto» sin definir) vivía abierto bajo la cuota:
            en vivo se leían tres estados que no cuadraban y el formulario
            parecía la página. Ahora es una sección avanzada colapsada; la
            cuota sigue arriba en una sola línea (llmQuotaAlert). */}
        {llm ? (
          <details className="rounded-lg border border-gray-800 p-4">
            <summary className="min-h-11 cursor-pointer py-2 text-sm font-medium text-gray-200">
              {t('settings.pages.ai.advancedTitle')}
            </summary>
            <p className="mb-3 text-xs text-gray-400">{t('settings.pages.ai.advancedHint')}</p>
            <div id="llm"><LlmSettingsForm initial={llm} /></div>
          </details>
        ) : <SectionRetry />}
        {llmUsage ? <div className="mt-4"><LlmUsagePanel usage={llmUsage} /></div> : null}
        {/* Preferencia local del navegador: no depende de la config LLM del
            servidor, por eso se muestra siempre (producto, 17-nov-2026). */}
        <div className="mt-4 border-t border-gray-800 pt-4"><BrainChatModelForm serverModel={llm?.model} llmAvailable={llm !== null} /></div>
      </Panel>
    </main>
  );
}
