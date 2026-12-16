'use client';
import { safeAssistantSourceUrl as safeSourceUrl } from '@/lib/research/assistant-contract';
import { useEffect, useRef, useState } from 'react';
import { hasWrongLanguageMarks, headlineLanguage, isTranslatableFor } from '@/lib/news-language';
import { useLocale, useT } from '@/lib/i18n/client';

// Cola con concurrencia 2, como NewsHeadline: antes era serie de 1 y una fila
// lenta (hasta 12 s de timeout) frenaba las traducciones de las demás filas.
const queue: Array<() => void> = [];
let running = 0;
function drain() { while (running < 2 && queue.length) { running++; queue.shift()!(); } }
// Promesas por titular Y locale: router.refresh() no vacía esta caché modular,
// así que cambiar de idioma debe pedir de nuevo, no reutilizar la promesa vieja.
const pending = new Map<string, Promise<string | null>>();
function translate(headline: string, locale: 'es' | 'en'): Promise<string | null> {
  const key = `${locale} ${headline}`;
  const existing = pending.get(key);
  if (existing) return existing;
  const job = new Promise<string | null>(resolve => {
    queue.push(() => {
      fetch('/api/news/translate-headline', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({headline}), signal:AbortSignal.timeout(12000)})
        .then(async response => {
          const data = response.ok ? await response.json() : null;
          // La autoridad es el idioma declarado por la API; las heurísticas
          // del texto son complemento, no autoridad (revisor, v3).
          resolve(data?.status === 'translated' && typeof data.text === 'string' && data.target_language === locale ? data.text : null);
        })
        .catch(() => resolve(null))
        .finally(() => { running--; drain(); });
    });
    drain();
  });
  if (pending.size >= 512) pending.delete(pending.keys().next().value!);
  pending.set(key, job);
  return job;
}

/** Display only. The original source remains accessible, never overwritten. */
export function ExternalNewsHeadline({headline, url, className = ''}: {headline: string; url?: string | null; className?: string}) {
  const t = useT();
  // Con Ajustes → Idioma en inglés no se traduce al español (antes un titular
  // en inglés se pasaba a español): se pinta el original sin aviso.
  const locale = useLocale();
  const english = locale === 'en';
  // La traducción se guarda con el titular al que pertenece: si el prop cambia,
  // no se pinta el texto de la fila anterior mientras llega la nueva.
  // La traducción se guarda con el titular Y el locale al que pertenece: si
  // cambia cualquiera de los dos, no se pinta ni se reutiliza el estado viejo.
  const [translation, setTranslation] = useState<{
    headline: string;
    locale: 'es' | 'en';
    text: string | null;
    state: 'loading' | 'translated' | 'original';
  } | null>(null);
  const current = translation?.headline === headline && translation?.locale === locale ? translation : null;
  const text = current?.text ?? null;
  const translationState = current?.state ?? 'idle';
  const ref = useRef<HTMLDivElement>(null);
  const canTranslate = headline.length <= 500 && headline.length >= 3 && isTranslatableFor(headline, english ? 'en' : 'es');
  useEffect(() => {
    // Regla espejo de needs_translation (lib/news-language.ts), la misma que
    // NewsHeadline: un titular ya español no dispara petición (el backend
    // también corta con not_needed, pero así se ahorra el POST por fila).
    if (!ref.current || !canTranslate) return;
    let active = true;
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      setTranslation({ headline, locale, text: null, state: 'loading' });
      translate(headline, locale).then(value => {
        if (!active) return;
        // Traducción parcial (conserva marcas del idioma origen): no se pinta
        // como titular en el idioma activo; mismo criterio que NewsHeadline.
        // Se muestra el original etiquetado como tal.
        const usable = value && !hasWrongLanguageMarks(value, locale) ? value : null;
        setTranslation({ headline, locale, text: usable, state: usable ? 'translated' : 'original' });
      });
    });
    observer.observe(ref.current);
    return () => {active = false;observer.disconnect();};
  }, [headline, canTranslate, locale]);
  // Si el titular es extranjero y no hay traducción utilizable, se dice: el
  // texto visible es el original, no una versión en español.
  const showOriginalLabel = isTranslatableFor(headline, english ? 'en' : 'es') && (translationState === 'original' || !canTranslate);
  // Zona táctil mínima en 375px: el titular era un inline
  // fragmentado (247,28x40 medido en /inicio) e inline-flex rompe el clamp.
  // Patrón: <a> exterior block min-h-11 y span interior con el line-clamp; el
  // div conserva tipografía y márgenes. Una sola caja enlazable: titular corto
  // 44px, 3 líneas 72px, >3 líneas 72px con ellipsis.
  const clamp = /(?:^|\s)(line-clamp-\d+)(?=\s|$)/.exec(className)?.[1] ?? null;
  const outerClassName = (clamp ? className.replace(clamp, '') : className).replace(/\s{2,}/g, ' ').trim();
  const innerClassName = clamp ? `${clamp} break-words` : 'break-words';
  const sourceHref = safeSourceUrl(url);
  return <div ref={ref}>
    <div className={outerClassName}>{sourceHref
      ? <a href={sourceHref} target="_blank" rel="noopener noreferrer" className="block min-h-12 break-words py-1 hover:text-teal-200"><span className={innerClassName}>{text ?? headline}</span></a>
      : <span className={innerClassName}>{text ?? headline}</span>}</div>
    {showOriginalLabel && <p className="mt-1 break-words text-sm leading-6 text-gray-300">{headlineLanguage(headline) === 'en' ? <span className="mr-1 rounded border border-gray-700/60 px-1 py-px text-xs font-semibold uppercase">EN</span> : null}{t('researchShared.translate.originalHeadline')}</p>}
    {text && <details className="mt-1 break-words text-sm leading-6 text-gray-300"><summary className="relative z-10 flex min-h-12 cursor-pointer items-center py-2 text-base">{t('researchShared.translate.autoViewOriginal')}</summary><p className="relative z-10 mt-1 break-words">{sourceHref ? <a href={sourceHref} target="_blank" rel="noopener noreferrer" className="block min-h-11 hover:underline"><span className="break-words">{headline}</span></a> : headline}</p></details>}
  </div>;
}
