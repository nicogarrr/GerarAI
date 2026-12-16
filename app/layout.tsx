import type { Metadata, Viewport } from "next";
import { cookies, headers } from "next/headers";
import LazyToaster from "@/components/ui/lazy-toaster";
import ServiceWorkerRegister from "@/components/pwa/ServiceWorkerRegister";
import InstallPromptBanner from "@/components/pwa/InstallPromptBanner";
import ClientErrorListeners from "@/components/errors/ClientErrorListeners";
import AnalyticsBeacon from "@/components/analytics/AnalyticsBeacon";
import { EARLY_OPEN_CAPTURE_JS } from "@/lib/early-open";
import { ACCESSIBILITY_EARLY_SCRIPT } from "@/lib/ui/accessibility-preferences";
import { APPLE_SPLASH_IMAGES } from "@/lib/pwa/apple-splash";
import { LocaleProvider } from "@/lib/i18n/client";
import { getLocale, getT } from "@/lib/i18n/server";
import { metadataBaseUrl } from "@/lib/config/site";
import { publicSans } from "@/lib/public-fonts";
import { resolveTextSize, TEXT_SIZE_COOKIE } from "@/lib/ui/text-size";
import { ExperienceModeProvider } from "@/components/ui/experience-mode";
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode } from "@/lib/ui/experience-mode";
import "./globals.css";

export async function generateMetadata(): Promise<Metadata> {
  // Título y descripciones en el idioma elegido (cookie); el español es el predeterminado.
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  return {
  applicationName: 'GerarAI',
  title: {
    default: t('shell.meta.title'),
    template: "%s | GerarAI"
  },
  description: t('shell.meta.description'),
  metadataBase: new URL(metadataBaseUrl()),
  openGraph: {
    siteName: 'GerarAI',
    title: t('shell.meta.title'),
    description: t('shell.meta.shareDescription'),
    locale: locale === 'en' ? 'en_US' : 'es_ES',
    type: 'website',
    images: [{ url: '/assets/og/cover.png', width: 1200, height: 630, alt: 'GerarAI' }],
  },
  twitter: {
    card: 'summary_large_image',
    title: t('shell.meta.title'),
    description: t('shell.meta.shareDescription'),
    images: ['/assets/og/cover.png'],
  },
  keywords: ["fundamental analysis", "investment thesis", "financial modeling", "research OS", t('shell.meta.keywordFundamental')],
  authors: [{ name: "GerarAI Team" }],
  creator: "GerarAI",
  icons: {
    icon: [
      { url: '/assets/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { url: '/assets/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
    apple: [{ url: '/assets/icons/apple-touch-icon.png', sizes: '180x180', type: 'image/png' }],
  },
  // Instalable en iPhone: pantalla completa sin chrome de Safari.
  appleWebApp: {
    capable: true,
    statusBarStyle: 'black-translucent',
    title: 'GerarAI',
    // Splash al abrir desde la pantalla de inicio (iOS elige por media
    // exacta; sin esto, fondo vacío). Lista y ficheros en lib/pwa/apple-splash.
    startupImage: APPLE_SPLASH_IMAGES.map(({ url, media }) => ({ url, media })),
  },
  robots: {
    // La app es una herramienta privada: el shell autenticado no debe
    // indexarse. Las unicas paginas publicas (landing, metodologia, ayuda)
    // declaran su propio `robots` para permitirlo.
    index: false,
    follow: false,
  },
  // Sin `alternates.canonical` aqui: un canonico en el layout raiz lo heredan
  // TODAS las rutas, y /metodologia y /help (indexables) pasaban a declarar
  // canonico '/' - se fusionaban con la landing en el indice. Cada pagina
  // publica declara el suyo (la landing ya tenia '/').
  };
}

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  maximumScale: 5,
  // La app dibuja bajo el notch/isla dinámica del iPhone (100dvh + safe-area).
  viewportFit: 'cover',
  // Con el teclado virtual abierto, el viewport de layout se encoge en vez
  // de quedar tapado por el teclado (Chrome Android): los diálogos y la
  // paleta, acotados con dvh, se adaptan y el campo enfocado no queda
  // debajo del teclado. iOS lo ignora (su dvh ya sigue al teclado visual
  // en Safari moderno); sin esto Android dejaba media paleta invisible.
  interactiveWidget: 'resizes-content',
  // Debe coincidir con el fondo real del body (`bg-gray-900` = #0a0a0b en
  // globals.css). Antes decía #101010 y el chrome del móvil se veía distinto
  // del contenido.
  themeColor: '#0a0a0b',
  // Mismo tema que `color-scheme: dark` en globals.css, ya en el <head>:
  // el navegador no pinta un primer fotograma de controles claros.
  colorScheme: 'dark',
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Idioma de la interfaz: cookie `gerarai_locale` (selector en Ajustes),
  // español por defecto. Leerla aquí hace dinámicas las rutas: el copy ya
  // depende de la request.
  const locale = await getLocale();
  const nonce = (await headers()).get('x-nonce') ?? undefined;
  // Tamaño de letra de este navegador (cookie); al entrar, la cuenta
  // manda y TextSizeSync lo refleja aquí y en la cookie.
  const jar = await cookies();
  const textSize = resolveTextSize(null, jar.get(TEXT_SIZE_COOKIE)?.value);
  // Nivel de detalle de este navegador (cookie), tambien en publicas y
  // auth: sin provider, el contexto caia a Experto y /metodologia
  // pintaba los terminos del glosario sin el trato Simple (objetivo de
  // 48 px, definicion en el nombre accesible) aunque el usuario hubiera
  // elegido Simple o no hubiera elegido nada (el defecto es Simple).
  // Dentro de la app, el layout autenticado anida su provider con el
  // nivel de la cuenta, que manda sobre esta cookie.
  const experienceMode = resolveExperienceMode(null, jar.get(EXPERIENCE_MODE_COOKIE)?.value);
  return (
    <html lang={locale} data-text-size={textSize} className={`dark ${publicSans.variable}`} suppressHydrationWarning>
      <body className="font-sans antialiased" suppressHydrationWarning>
        {/* nosemgrep: semgrep.gerarai-dangerously-set-inner-html -- script estatico de captura pre-hidratacion: constante controlada de lib/early-open.ts, sin datos de usuario ni de terceros; el nonce CSP lo autoriza en cada peticion. Va en el layout RAIZ: este no se remonta en navegaciones cliente, asi que React nunca lo renderiza en cliente (el error "Encountered a script tag" y su omision silenciosa solo ocurren al montar un arbol nuevo); llega siempre en el HTML inicial, que es donde corre. */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: EARLY_OPEN_CAPTURE_JS }} />
        {/* nosemgrep: semgrep.gerarai-dangerously-set-inner-html -- script estatico de preferencias de lectura/tacto antes de pintar: constante controlada de lib/ui/accessibility-preferences.ts, sin datos de usuario ni de terceros (solo lee la clave propia de localStorage y valida cada valor contra la lista cerrada); el nonce CSP lo autoriza en cada peticion. Sin esto la pagina naceria con la letra normal y saltaria al hidratar. Va en el layout RAIZ por el mismo motivo que el script anterior. */}
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: ACCESSIBILITY_EARLY_SCRIPT }} />
        <LocaleProvider locale={locale}><ExperienceModeProvider mode={experienceMode}>{children}</ExperienceModeProvider>
{process.env.NODE_ENV === 'production' ? (
  /* Banner discreto de instalación: solo existe donde el SW registra
     (producción), y solo sale si el navegador declara la app instalable.
     Después de children: en móvil vive en flujo, no tapa el contenido.
     DENTRO del LocaleProvider: usa useT() y montado fuera siempre salía en
     español, también con la página en inglés (QA 2026-12-16). */
  <InstallPromptBanner />
) : null}</LocaleProvider>
        <LazyToaster />
        {/* Service worker (app shell + fallback offline). Solo en build de
            producción: en dev las cachés del SW estorban al hot-reload. */}
{process.env.NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED === 'true' ? <AnalyticsBeacon /> : null}
<ClientErrorListeners />
{process.env.NODE_ENV === 'production' ? <ServiceWorkerRegister /> : null}
      </body>
    </html>
  );
}
