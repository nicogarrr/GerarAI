import { ScrollPreserver } from "@/components/layout/ScrollPreserver";
import { InAppHistoryTracker } from "@/components/common/HistoryBackLink";
import Breadcrumbs from "@/components/layout/Breadcrumbs";
import { InfoTip } from "@/components/ui/info-tip";
import Header from "@/components/Header";
import BottomNav from "@/components/layout/BottomNav";
import { GlobalBrain } from "@/components/brain/GlobalBrain";
import CompareTray from "@/components/search/CompareTray";
import OpenStockTabs from "@/components/workspace/OpenStockTabs";
import { pestanasEnabled } from "@/lib/pestanas-acciones-listas";
import GuidedTourGate from "@/components/GuidedTourGate";
import Sidebar from "@/components/layout/Sidebar";
import { SIDEBAR_COLLAPSED_COOKIE } from "@/lib/ui/sidebar-preference";
import { ExperienceModeProvider } from "@/components/ui/experience-mode";
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode, type ExperienceMode } from "@/lib/ui/experience-mode";
import { resolveTextSize, TEXT_SIZE_COOKIE, type TextSize } from "@/lib/ui/text-size";
import TextSizeSync from "@/components/ui/text-size-sync";
import OnlineBanner from "@/components/OnlineBanner";
import { ServiceStatusBanner } from "@/components/system/ServiceStatusBanner";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { requireAuthenticatedUser } from "@/lib/auth/require-user";
import { redirect } from "next/navigation";
import { AppError } from "@/lib/types/errors";
import { ACCOUNT_PENDING_CODE, ACCOUNT_REJECTED_CODE } from "@/lib/auth/account-approval";
import { cuentaPendienteHref } from "@/lib/auth/pending-account";
import { cookies, headers } from "next/headers";
import { redirectToSignIn } from "@/lib/auth/sign-in-redirect";
import React from "react";
import { PrivateViewCacheScope } from "@/components/PrivateViewCacheScope";
import { LastGoodScreen } from "@/components/cache/LastGoodScreen";
import { getT } from "@/lib/i18n/server";
import { createSsrTimer, MW_START_HEADER } from "@/lib/home/ssr-timing";
import { REQUESTED_PATH_HEADER } from "@/lib/auth/safe-redirect";

export const dynamic = "force-dynamic";
export const revalidate = 0;
// Las server actions (chat Cerebro) heredan el limite del segmento: sin esto la
// funcion se corta antes que el backend (respuestas de 25-36 s) y el cliente
// muestra "No se pudo completar la respuesta". 60 s es el maximo del plan Hobby.
export const maxDuration = 60;

async function getLayoutUser(): Promise<User & { experienceMode: ExperienceMode | null; textSize: TextSize | null }> {
    try {
        const user = await requireAuthenticatedUser();
        return {
            id: user.id,
            name: user.name ?? user.email ?? 'Usuario',
            email: user.email ?? '',
            experienceMode: user.experienceMode ?? null,
            textSize: user.textSize ?? null,
        };
    } catch (error) {
        // Cuenta pending/rejected con sesión viva: pantalla de estado honesta.
        // Mandarla a /sign-in era un bucle: el shell de auth redirige a /inicio
        // a quien tiene sesión, y aquí la cuenta inactiva vuelve a caer al 403.
        if (error instanceof AppError
            && (error.code === ACCOUNT_PENDING_CODE || error.code === ACCOUNT_REJECTED_CODE)) {
            redirect(cuentaPendienteHref(error.code === ACCOUNT_REJECTED_CODE ? 'rechazada' : 'pendiente'));
        }
        return redirectToSignIn();
    }
}

const Layout = async ({ children }: { children: React.ReactNode }) => {
    // Solo observabilidad (lib/home/ssr-timing.ts): atribuye el TTFB del documento.
    const ssr = createSsrTimer();
    const [user, t] = await Promise.all([
        ssr.measure('auth', getLayoutUser),
        ssr.measure('i18n', getT),
    ]);
    // Las populares del buscador NO se esperan aqui: resolverlas antes del
    // primer byte retrasaba el TTFB de CADA pagina autenticada (llamada
    // Finnhub/DB) aunque el usuario nunca abriese el buscador. SearchCommand
    // las carga perezosamente al abrirse por primera vez y las reutiliza el
    // resto de la sesion; el header se monta una sola vez igualmente.
    // Primera visita (sin cookie) = menu expandido. Solo se pliega cuando el
    // usuario lo eligio explicitamente ('1').
    const { collapsed, experienceMode, textSize } = await ssr.measure('cookies', () => cookies().then(
        (jar) => ({
            collapsed: jar.get(SIDEBAR_COLLAPSED_COOKIE)?.value === '1',
            // Manda la elección de la cuenta; la cookie es el respaldo
            // de este navegador. Sin elección en ninguno, Simple: es
            // el nivel efectivo y el que Perfil muestra marcado.
            experienceMode: resolveExperienceMode(user.experienceMode, jar.get(EXPERIENCE_MODE_COOKIE)?.value),
            textSize: resolveTextSize(user.textSize, jar.get(TEXT_SIZE_COOKIE)?.value),
        }),
    ));
    const requestHeaders = await headers();
    const logLine = ssr.line(
        (requestHeaders.get(REQUESTED_PATH_HEADER) ?? '').split('?')[0],
        requestHeaders.get(MW_START_HEADER),
    );
    if (logLine) console.info(logLine);

    return (
        <ExperienceModeProvider mode={experienceMode}>
        <TextSizeSync size={textSize} />
        <div data-brain-owner={user.id} data-experience-mode={experienceMode} className="flex min-h-dvh flex-col text-gray-300">
            <a href="#content" className="skip-link">{t('landing.shell.skipLink')}</a>

            {/* Banner y header comparten un unico contenedor pegajoso: asi el
                aviso de "sin conexion" no desaparece al hacer scroll, y el
                alto de la zona pegajosa (--shell-top) queda derivado del propio
                DOM en vez de medido por JS. */}
            <div className="shell-sticky sticky top-0 z-50">
                <OnlineBanner />
                <Header user={user} experienceMode={experienceMode} />
            </div>
            {/* El aviso de servicio no tapa el menú al hacer scroll. Traducir
                aquí evita cargar toda Ayuda en el navegador de cada ruta. */}
            <ServiceStatusBanner
                degraded={t('help.status.degraded')}
                unknown={t('help.status.unknown')}
                details={t('help.status.link')}
            />

            <div className="flex flex-1 items-start">
                {/* Sidebar lee la query (pestaña DCA en /propicks): Suspense
                    propio para que no arrastre la página a CSR. */}
                <React.Suspense fallback={<aside aria-hidden="true" className="sticky top-[var(--shell-top)] hidden h-[calc(100dvh-var(--shell-top))] w-[var(--sidebar-w)] shrink-0 border-r border-gray-700/50 md:block" />}>
                    <Sidebar collapsed={collapsed} />
                </React.Suspense>
                <div className="app-content min-w-0 flex-1 pl-[calc(1rem+env(safe-area-inset-left))] pr-[calc(1rem+env(safe-area-inset-right))] pb-[var(--bottom-nav-clearance)] pt-5 md:pl-[calc(1.5rem+env(safe-area-inset-left))] md:pr-[calc(1.5rem+env(safe-area-inset-right))] md:pb-24 md:py-6 lg:pl-[calc(2rem+env(safe-area-inset-left))] lg:pr-[calc(2rem+env(safe-area-inset-right))]">
                    {/* Pestañas de acciones abiertas y listas con nombre:
                        solo con NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS=1
                        (apagado por defecto, sin barra). */}
                    {pestanasEnabled() ? <OpenStockTabs userId={user.id} /> : null}
                    <Breadcrumbs />
                    <ErrorBoundary>
                        {/* Último dato bueno de las pantallas motor: si una
                            cae, sirve su última copia buena fechada. Fuera
                            del registro (cartera, alertas, DCA…) no envuelve. */}
                        <PrivateViewCacheScope key={user.id} userId={user.id}><LastGoodScreen>{children}</LastGoodScreen></PrivateViewCacheScope>
                    </ErrorBoundary>
                    <footer className="mt-12 border-t border-gray-800 pt-6 pb-2">
                        <nav aria-label={t('landing.footer.navAria')} className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/metodologia">{t('landing.nav.methodology')}</a>
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/help">{t('landing.nav.help')}</a>
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/estado">{t('help.status.link')}</a>
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/privacidad">{t('landing.nav.privacy')}</a>
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/terminos">{t('landing.nav.terms')}</a>
                            <a className="inline-flex min-h-11 items-center text-gray-400 underline-offset-4 hover:text-teal-300 hover:underline" href="/cookies">{t('landing.privacidad.footer.cookies')}</a>
                            {/* Descargo tras la (i), como en el pie público: visible
                                en cada página duplicaba los avisos de cada sección. */}
                            <InfoTip label="GerarAI"><p>{t('landing.footer.disclaimer')}</p></InfoTip>
                        </nav>
                    </footer>
                </div>
            </div>
            <BottomNav />
            {/* Bandeja persistente del comparador: sobrevive a navegar y
                recargar; solo aparece si hay empresas marcadas. */}
            <CompareTray />
            <ScrollPreserver />
            <InAppHistoryTracker />
            {/* Cerebro global: una sola instancia para toda la app, con
                contexto de página explícito. Solo lectura. */}
            <GlobalBrain userId={user.id} />
            {/* Tour de primera vez: tooltip «Paso N de 6» sobre la barra
                inferior; una vez por usuario, repetible desde Ayuda. */}
            {/* El tour solo existe con ?tour=1: la puerta lo importa
                entonces, no en cada pagina autenticada. */}
            <GuidedTourGate userId={user.id} />
        </div>
        </ExperienceModeProvider>
    );
};

export default Layout;
