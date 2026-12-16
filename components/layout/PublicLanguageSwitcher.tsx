'use client';

import { usePathname, useRouter } from 'next/navigation';

import { LOCALE_COOKIE, type Locale } from '@/lib/i18n/locale';
import { hardNavigate } from '@/lib/ui/hard-navigate';

/**
 * Contraparte española de cada ruta pública de idioma fijo inglés: en
 * `/en` y `/demo` el cuerpo es inglés siempre (lib/public/fixed-english),
 * así que «Español» no puede ser solo cambiar la cookie: hay que cruzar a
 * la página hermana con recarga completa.
 */
const SPANISH_COUNTERPART: Record<string, string> = { '/en': '/', '/demo': '/ejemplo' };

/**
 * Selector de idioma visible de las páginas públicas (QA 2026-12-16: en
 * las páginas ES no había enlace a la versión inglesa y desde /en los
 * enlaces llevaban a páginas en español sin aviso ni selector).
 * Mismo patrón que Ajustes → Idioma (cookie `gerarai_locale`), aquí sin
 * cuenta: «English» pasa todo el árbol público a inglés y «Español» lo
 * devuelve al español; en las rutas de idioma fijo cruza a la contraparte.
 * La etiqueta es el nombre del idioma DESTINO (endónimo), como es
 * convención en selectores de idioma.
 */
export default function PublicLanguageSwitcher({
    locale,
    label,
    ariaLabel,
    className,
}: {
    locale: Locale;
    label: string;
    ariaLabel: string;
    className?: string;
}) {
    // Nombre accesible = etiqueta visible + aclaración (WCAG 2.5.3 Label in
    // Name: un aria-label que REEMPLAZA el texto visible deja fuera el
    // comando de voz que lee la etiqueta). El endónimo lleva su `lang` para
    // que la voz lo pronuncie en su idioma.
    const router = useRouter();
    const pathname = usePathname() ?? '';
    const target: Locale = locale === 'es' ? 'en' : 'es';

    function switchLanguage() {
        document.cookie = `${LOCALE_COOKIE}=${target}; path=/; max-age=31536000; samesite=lax`;
        const counterpart = target === 'es' ? SPANISH_COUNTERPART[pathname] : undefined;
        if (counterpart) {
            hardNavigate(counterpart);
            return;
        }
        // `?lang=` manda sobre la cookie en la petición: sin limpiarlo, el
        // cambio explícito del selector no se vería en esta página. El resto
        // de la query (filtros) y el fragmento se conservan.
        const url = new URL(window.location.href);
        url.searchParams.delete('lang');
        router.replace(`${url.pathname}${url.search}${url.hash}`);
    }

    return (
        <button
            type="button"
            onClick={switchLanguage}
            className={
                className ??
                'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg px-2 text-sm font-semibold text-gray-300 transition-colors hover:bg-gray-700/50 hover:text-white'
            }
        >
            <span lang={target}>{label}</span>{' '}
            <span className="sr-only">{ariaLabel}</span>
        </button>
    );
}
