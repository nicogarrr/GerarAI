import { getT } from '@/lib/i18n/server';
import type { Metadata } from 'next';
import { getPortfolioCurrencySettings } from '@/lib/actions/portfolio-settings.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { getAuth } from '@/lib/better-auth/auth';
import { cookies, headers as nextHeaders } from 'next/headers';
import SettingsNav from '@/components/settings/SettingsNav';
import SectionRetry from '@/components/settings/SectionRetry';
import { withSettingsTimeout } from '@/lib/settings/with-timeout';
import { Panel } from '@/components/ui/panel';
import BaseCurrencyForm from '@/components/settings/BaseCurrencyForm';
import LanguageForm from '@/components/settings/LanguageForm';
import UsernameForm from '@/components/settings/UsernameForm';
import { InvestorProfileSettings } from '@/components/research/InvestorProfilePanel';
import HorizonForm from '@/components/settings/HorizonForm';
import ExperienceModeForm from '@/components/settings/ExperienceModeForm';
import TextSizeForm from '@/components/settings/TextSizeForm';
import HomeCustomizeForm from '@/components/settings/HomeCustomizeForm';
import PrivacyModeForm from '@/components/settings/PrivacyModeForm';
import AppearancePreview from '@/components/settings/AppearancePreview';
import { APPEARANCE_COOKIE, resolveAppearance } from '@/lib/ui/appearance';
import { EXPERIENCE_MODE_COOKIE, parseExperienceModeChoice, resolveExperienceMode } from '@/lib/ui/experience-mode';
import { parseTextSizeChoice, resolveTextSize, TEXT_SIZE_COOKIE } from '@/lib/ui/text-size';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('settings.pages.profile.title') };
}

export default async function SettingsProfilePage() {
  let accountExperienceMode: string | null = null;
  let accountTextSize: string | null = null;
  let accountHomeLayout: string | null = null;
  try {
    const accountUser = await requireAuthenticatedUser();
    accountExperienceMode = accountUser.experienceMode ?? null;
    accountTextSize = accountUser.textSize ?? null;
    accountHomeLayout = accountUser.homeLayout ?? null;
  } catch {
    return redirectToSignIn();
  }
  // Nombre de usuario público (fase 3): viene del documento de sesión;
  // las cuentas antiguas no lo tienen y el formulario les deja elegirlo.
  const session = await getAuth().then(async (auth) => auth.api.getSession({ headers: await nextHeaders() })).catch(() => null);
  const sessionUser = session?.user as { username?: unknown; tradingHorizon?: unknown } | undefined;
  const username = typeof sessionUser?.username === 'string' ? sessionUser.username : null;
  const horizon = typeof sessionUser?.tradingHorizon === 'string' ? sessionUser.tradingHorizon : null;
  const t = await getT();
  // Techo de 10 s (lib/settings/with-timeout): sin él la lectura podía
  // tardar hasta ~24 s (15 s + reintento automático) antes de pintar el
  // SectionRetry. La sesión (auth local) no lleva techo: no va al backend.
  const currency = await withSettingsTimeout(getPortfolioCurrencySettings().catch(() => null));
  // Nivel efectivo: manda la cuenta; la cookie es el respaldo local;
  // sin elección en ninguno, Simple. Siempre hay un nivel marcado: el
  // mismo que está pintando Inicio y la ficha (antes ninguno salía
  // marcado aunque la app ya pintaba con un nivel efectivo).
  const cookieJar = await cookies();
  const cookieExperienceMode = cookieJar.get(EXPERIENCE_MODE_COOKIE)?.value ?? null;
  const experienceMode = resolveExperienceMode(accountExperienceMode, cookieExperienceMode);
  const textSize = resolveTextSize(accountTextSize, cookieJar.get(TEXT_SIZE_COOKIE)?.value);

  const appearance = resolveAppearance(cookieJar.get(APPEARANCE_COOKIE)?.value);

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <h1 className="text-3xl font-bold tracking-tight text-ink-heading">{t('settings.pages.profile.title')}</h1>
      <SettingsNav />
      <Panel id="nivel" className="scroll-mt-24" title={t('settings.experience.title')} description={t('settings.experience.description')}>
        <ExperienceModeForm initial={experienceMode} accountChoice={parseExperienceModeChoice(accountExperienceMode)} />
      </Panel>
      <Panel id="letra" className="scroll-mt-24" title={t('settings.textSize.title')} description={t('settings.textSize.description')}>
        <TextSizeForm initial={textSize} accountChoice={parseTextSizeChoice(accountTextSize)} />
      </Panel>
      <AppearancePreview key={appearance} initial={appearance} />
      {/* Personalizar Inicio y modo privacidad: antes en Inicio y en el
          menú de usuario; ahora solo aquí (orden 2026-12-19). */}
      <Panel id="inicio" className="scroll-mt-24" title={t('home.customize.title')} description={t('home.customize.hint')}>
        <HomeCustomizeForm initialLayout={accountHomeLayout} />
      </Panel>
      <Panel id="privacidad" className="scroll-mt-24" title={t('settings.privacyMode.title')} description={t('settings.privacyMode.description')}>
        <PrivacyModeForm />
      </Panel>
      <Panel title={t('settings.language.title')} description={t('settings.language.description')}>
        <LanguageForm />
      </Panel>
      <Panel id="username" className="scroll-mt-24" title={t('settings.username.title')} description={t('settings.username.description')}>
        <UsernameForm initial={username} />
      </Panel>
      <Panel id="perfil-inversor" className="scroll-mt-24" title={t('research.investorProfile.title')} description={t('research.investorProfile.description')}>
        <InvestorProfileSettings />
      </Panel>
      <Panel title={t('settings.horizon.title')} description={t('settings.horizon.description')}>
        <HorizonForm initial={horizon} />
      </Panel>
      <Panel title={t('settings.currency.title')} description={t('settings.currency.description')}>
        {currency ? <BaseCurrencyForm initial={currency} /> : <SectionRetry />}
      </Panel>
      {/* Sin ningún control dentro: tres viñetas estáticas ocupaban
          media pantalla móvil entre ajustes que sí se tocan. Plegable
          cerrado; la descripción sigue en la (i) del título. */}
      <Panel collapsible title={t('settings.privacyDefaults.title')} description={t('settings.privacyDefaults.description')}>
        <ul className="grid gap-2 text-sm leading-6 text-chrome-ink">
          <li>{t('settings.privacyDefaults.profile')}</li>
          <li>{t('settings.privacyDefaults.portfolio')}</li>
          <li>{t('settings.privacyDefaults.community')}</li>
        </ul>
      </Panel>
    </main>
  );
}
