"use client";
import { safeAssistantSourceUrl as safeSourceUrl } from '@/lib/research/assistant-contract';
import { useEffect, useRef, useState } from 'react';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';
import { newsDisplayTitle } from '@/lib/news-display';
import { hasEnglishMarks, hasWrongLanguageMarks, headlineLanguage, isTranslatableFor } from '@/lib/news-language';
import { useLocale, useT } from '@/lib/i18n/client';
import { RelatedTickersStrip } from '@/components/research/RelatedTickersStrip';

const queue: Array<() => void> = [];
let running = 0;
function drain() { while (running < 2 && queue.length) { running++; queue.shift()!(); } }
function translate(id: number, locale: 'es' | 'en'): Promise<string | null> {
  return new Promise(resolve => {
    queue.push(() => {
      fetch(`/api/news/${id}/translation`, {method:'POST', signal:AbortSignal.timeout(14000)})
        .then(async res => { const data = res.ok ? await res.json() : null; resolve(data?.status === 'translated' && typeof data.text === 'string' && data.target_language === locale ? data.text : null); })
        .catch(() => resolve(null)).finally(() => {running--;drain();});
    });
    drain();
  });
}

export function NewsHeadline({ event }: { event: ResearchNewsEvent }) {
  const t = useT();
  // Con Ajustes → Idioma en inglés no se traduce al español: el titular sale
  // tal cual lo publicó la fuente (antes un titular en inglés se pasaba a español).
  const locale = useLocale();
  const english = locale === 'en';
  const original = event.original_headline ?? event.title;
  // La traducción solo vale en SU idioma declarado (target_language): con
  // otro elegido se muestra el original y se vuelve a pedir. Las marcas del
  // idioma origen son complemento, no autoridad (revisor, v3).
  const cachedTranslation = event.headline_translation && event.headline_translation.target_language === locale
    ? event.headline_translation.text
    : null;
  // v4: el estado va ligado a {eventId, original, locale} (no solo locale):
  // una fila React reutilizada con otro evento/versión ignora el estado viejo.
  const key = `${event.id}|${original}|${locale}`;
  const needsTranslation = event.headline_from_source !== false && isTranslatableFor(original, locale);
  const [translated, setTranslated] = useState<{key: string; text: string} | null>(
    // Sin traducción que toque (titular ya en el idioma activo o generado
    // por GerarAI) se pinta el original verbatim: una traducción cacheada
    // de otra pasada no sustituye el titular de la fuente.
    needsTranslation && cachedTranslation && !hasWrongLanguageMarks(cachedTranslation, locale) ? {key, text: cachedTranslation} : null,
  );
  // El intento de traducción ya resolvió sin texto: el titular que se ve es
  // el original de la fuente y se etiqueta como tal (antes no se decía nada
  // y un titular en inglés parecía contenido en español sin traducir).
  // El fallo también va por clave: un intento fallido de otro evento/locale
  // no etiqueta esta fila.
  const [failedKey, setFailedKey] = useState<string | null>(
    needsTranslation && !english && cachedTranslation && hasEnglishMarks(cachedTranslation) ? key : null,
  );
  const translationFailed = failedKey === key;
  const ref = useRef<HTMLDivElement>(null);
  // El estado va por titular Y por locale: cambiar de idioma (router.refresh
  // no vacía la caché modular) vuelve a pedir en vez de reutilizar texto viejo.
  const usableTranslation = needsTranslation && translated && translated.key === key ? translated.text : null;
  useEffect(() => {
    if (!needsTranslation || usableTranslation || !ref.current) return;
    let active = true;
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      translate(event.id, locale).then(text => {if (active) { if (text && !hasWrongLanguageMarks(text, locale)) setTranslated({key, text}); else setFailedKey(key); }});
    });
    observer.observe(ref.current);
    return () => {active=false;observer.disconnect();};
  }, [key, event.id, needsTranslation, usableTranslation, locale]);
  const title = usableTranslation ?? newsDisplayTitle(event.title, event.ticker, event.headline_from_source, event.original_headline);
  const sourceHref = safeSourceUrl(event.url);
  return <div ref={ref} className="break-words">
    {sourceHref ? <a className="inline-flex min-h-12 items-center break-words py-1 hover:text-teal-200" href={sourceHref} rel="noreferrer" target="_blank">{title}</a> : title}
    {!usableTranslation && needsTranslation && translationFailed ? <p className="mt-1 break-words text-sm leading-6 text-gray-300">{headlineLanguage(original) === 'en' ? <span className="mr-1 rounded border border-gray-700/60 px-1 py-px text-xs font-semibold uppercase">EN</span> : null}{t('researchShared.translate.originalHeadline')}</p> : null}
    {usableTranslation ? <><span className="mt-1 block text-sm text-gray-400">{t('researchShared.translate.autoLabel')}</span><details className="mt-1 break-words text-sm leading-6 text-gray-300"><summary className="flex min-h-12 cursor-pointer items-center py-2 text-base">{t('researchShared.translate.viewOriginal')}</summary><p className="mt-1 break-words">{original}</p></details></> : null}
    <RelatedTickersStrip items={event.related_tickers} locale={english ? 'en' : 'es'} />
  </div>;
}
