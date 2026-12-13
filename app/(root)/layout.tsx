import SectionNav from "@/components/layout/SectionNav";
import { ScrollPreserver } from "@/components/layout/ScrollPreserver";
import { InAppHistoryTracker } from "@/components/common/HistoryBackLink";
import Breadcrumbs from "@/components/layout/Breadcrumbs";
import Header from "@/components/Header";
import BottomNav from "@/components/layout/BottomNav";
import { GlobalBrain } from "@/components/brain/GlobalBrain";
import GuidedTour from "@/components/GuidedTour";
import Sidebar from "@/components/layout/Sidebar";
import { SIDEBAR_COLLAPSED_COOKIE } from "@/lib/ui/sidebar-preference";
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
import { getT } from "@/lib/i18n/server";
import { createSsrTimer, MW_START_HEADER } from "@/lib/home/ssr-timing";
import { REQUESTED_PATH_HEADER } from "@/lib/auth/safe-redirect";

export const dynamic = "force-dynamic";
export const revalidate = 0;
// Las server actions (chat Cerebro) heredan el limite del segmento: sin esto la
// funcion se corta antes que el backend (respuestas de 25-36 s) y el cliente
// muestra "No se pudo completar la respuesta". 60 s es el maximo del plan Hobby.
export const maxDuration = 60;

async function getLayoutUser(): Promise<User> {
    try {
        const user = await requireAuthenticatedUser();
        return {
            id: user.id,
            name: user.name ?? user.email ?? 'Usuario',
            email: user.email ?? '',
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
    const collapsed = await ssr.measure('cookies', () => cookies().then(
        (jar) => jar.get(SIDEBAR_COLLAPSED_COOKIE)?.value === '1',
    ));
    const requestHeaders = await headers();
    const logLine = ssr.line(
        (requestHeaders.get(REQUESTED_PATH_HEADER) ?? '').split('?')[0],
        requestHeaders.get(MW_START_HEADER),
    );
    if (logLine) console.info(logLine);

    return (
        <div data-brain-owner={user.id} className="flex min-h-dvh flex-col text-gray-300">
            <a href="#content" className="skip-link">{t('landing.shell.skipLink')}</a>

            {/* Banner y header comparten un unico contenedor pegajoso: asi el
                aviso de "sin conexion" no desaparece al hacer scroll, y el
                alto de la zona pegajosa (--shell-top) queda derivado del propio
                DOM en vez de medido por JS. */}
            <div className="shell-sticky sticky top-0 z-50">
                <OnlineBanner />
                <ServiceStatusBanner />
                <Header user={user} />
            </div>

            <div className="flex flex-1 items-start">
                <Sidebar collapsed={collapsed} />
                {/* Margen horizontal de TODA la app autenticada: vive solo
                    aqui (1/1.5/2rem + safe-area). Ninguna pagina anade px-*
                    en su <main>: duplicaba el margen en unas pantallas y
                    dejaba otras pegadas a la izquierda en comparacion
                    (Noticias, 2026-12-13). El ancho lo fija cada pagina con
                    el contenedor comun: datos max-w-[1600px], lectura
                    max-w-2xl..5xl, siempre mx-auto w-full. Guard:
                    tests/unit/design-system/page-container-guard.test.ts */}
                <div className="min-w-0 flex-1 pl-[calc(1rem+env(safe-area-inset-left))] pr-[calc(1rem+env(safe-area-inset-right))] pb-[calc(4.5rem+env(safe-area-inset-bottom))] pt-5 md:pl-[calc(1.5rem+env(safe-area-inset-left))] md:pr-[calc(1.5rem+env(safe-area-inset-right))] md:pb-24 md:py-6 lg:pl-[calc(2rem+env(safe-area-inset-left))] lg:pr-[calc(2rem+env(safe-area-inset-right))]">
                    {/* Migas y subnav comparten el contenedor de datos: su
                        borde izquierdo coincide con el del contenido en
                        pantallas anchas, no queda pegado al sidebar. */}
                    <div className="mx-auto w-full max-w-[1600px]">
                        <Breadcrumbs />
                        <SectionNav />
                    </div>
                    <ErrorBoundary>
                        <PrivateViewCacheScope key={user.id} userId={user.id}>{children}</PrivateViewCacheScope>
                    </ErrorBoundary>
                </div>
            </div>
            <BottomNav />
            <ScrollPreserver />
            <InAppHistoryTracker />
            {/* Cerebro global: una sola instancia para toda la app, con
                contexto de página explícito. Solo lectura. */}
            <GlobalBrain userId={user.id} />
            {/* Tour de primera vez: tooltip «Paso N de 6» sobre la barra
                inferior; una vez por usuario, repetible desde Ayuda. */}
            <React.Suspense fallback={null}>
                <GuidedTour userId={user.id} />
            </React.Suspense>
        </div>
    );
};

export default Layout;
