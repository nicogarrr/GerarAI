import { getT } from '@/lib/i18n/server';
import DcaAlertsForm from '@/components/settings/DcaAlertsForm';
import LanguageForm from '@/components/settings/LanguageForm';
import type { DcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import IBKRConnectionForm from '@/components/settings/IBKRConnectionForm';
import type { IBKRConnection } from '@/lib/actions/ibkr-settings.actions';
import SettingsSection from '@/components/settings/SettingsSection';
import BaseCurrencyForm from '@/components/settings/BaseCurrencyForm';
import LlmSettingsForm from '@/components/settings/LlmSettingsForm';
import BrainChatModelForm from '@/components/settings/BrainChatModelForm';
import LlmUsagePanel from '@/components/settings/LlmUsagePanel';
import TaxDeclarantForm from '@/components/settings/TaxDeclarantForm';
import TelegramLinkPanel from '@/components/settings/TelegramLinkPanel';
import { Panel } from '@/components/ui/panel';
import UsernameForm from '@/components/settings/UsernameForm';
import type { LlmSettings, LlmUsage } from '@/lib/actions/llm-settings.actions';
import type { PortfolioCurrencySettings } from '@/lib/actions/portfolio-settings.actions';
import type { TaxDeclarant } from '@/lib/actions/taxes.actions';

export type SettingsContentProps = {
  dca?: DcaAlertSettings | null;
  declarant: TaxDeclarant | null;
  llm: LlmSettings | null;
  llmUsage?: LlmUsage | null;
  currency: PortfolioCurrencySettings | null;
  ibkr: IBKRConnection | null;
  username: string | null;
};

export default async function SettingsContent({ declarant, llm, llmUsage, currency, ibkr, dca, username }: SettingsContentProps) {
  const t = await getT();
  const unavailable = <p className="text-sm text-gray-400">{t('settings.unavailable')}</p>;
  return (
    {/* Ancho de escritorio (W17): la columna max-w-3xl (768 px) dejaba los
        laterales vacíos a 1920 px. Por debajo de xl se mantiene la columna
        única; a partir de xl el tope es 1600 px y los paneles fluyen en 2
        columnas reales (título y navegación ocupan las dos). Solo ancho y
        columnas: la estructura de páginas de Ajustes es del W6. */}
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5 xl:max-w-[1600px] xl:grid xl:grid-cols-2">
      <h1 className="text-3xl font-bold tracking-tight text-gray-100 xl:col-span-2">{t('settings.title')}</h1>
      <nav aria-label={t('settings.navAria')} className="flex flex-wrap gap-2 text-sm xl:col-span-2">
        {[
          ['idioma', t('settings.sections.language')], ['usuario', t('settings.sections.username')], ['ibkr', t('settings.sections.ibkr')], ['divisa', t('settings.sections.currency')], ['telegram', t('settings.sections.telegram')], ['dca', t('settings.sections.dca')], ['llm', t('settings.sections.llm')], ['fiscal', t('settings.sections.tax')],
        ].map(([id, label]) => (
          <a className="flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-gray-700/70 bg-surface-1/80 px-3.5 text-gray-300 transition-colors hover:border-teal-500/50 hover:bg-surface-2 hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-400" href={`#${id}`} key={id}>
            {label}
          </a>
        ))}
      </nav>
      <Panel className="scroll-mt-24" id="idioma" title={t('settings.language.title')} description={t('settings.language.description')}>
        <LanguageForm />
      </Panel>
      <Panel className="scroll-mt-24" id="usuario" title={t('settings.username.title')} description={t('settings.username.description')}>
        <UsernameForm initial={username} />
      </Panel>
      <Panel className="scroll-mt-24" id="ibkr" title={t('settings.ibkr.title')} description="">
        {ibkr ? <IBKRConnectionForm initial={ibkr} /> : unavailable}
      </Panel>
      <Panel
        className="scroll-mt-24"
        description={t('settings.currency.description')}
        id="divisa"
        title={t('settings.currency.title')}
      >
        {currency ? <BaseCurrencyForm initial={currency} /> : unavailable}
      </Panel>
      <Panel className="scroll-mt-24" id="telegram" title={t('settings.telegram.title')}>
        <TelegramLinkPanel />
      </Panel>
      <Panel className="scroll-mt-24" id="dca" title={t('settings.dca.title')}>
        {dca ? <DcaAlertsForm initial={dca} /> : unavailable}
      </Panel>
      <SettingsSection
        description={llm?.source === 'tenant' ? t('settings.llm.descriptionTenant') : t('settings.llm.descriptionPlatform')}
        id="llm"
        title={t('settings.llm.title')}
      >
        {llm ? <LlmSettingsForm initial={llm} /> : unavailable}
        {llmUsage ? <div className="mt-4"><LlmUsagePanel usage={llmUsage} /></div> : null}
        {/* Preferencia local del navegador: no depende de la config LLM del
            servidor, por eso se muestra siempre (producto, 17-nov-2026). */}
        <div className="mt-4 border-t border-gray-800 pt-4"><BrainChatModelForm serverModel={llm?.model} /></div>
      </SettingsSection>
      <SettingsSection
        description={t('settings.tax.description')}
        id="fiscal"
        title={t('settings.tax.title')}
      >
        {declarant ? <TaxDeclarantForm initial={declarant} /> : unavailable}
      </SettingsSection>
    </main>
  );
}
