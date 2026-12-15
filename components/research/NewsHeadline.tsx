"use client";
import { safeAssistantSourceUrl as safeSourceUrl } from '@/lib/research/assistant-contract';
import { useEffect, useRef, useState } from 'react';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';
import { newsDisplayTitle } from '@/lib/news-display';
import { hasEnglishMarks, headlineLanguage, isTranslatable } from '@/lib/news-language';
import { useLocale, useT } from '@/lib/i18n/client';
import { RelatedTickersStrip } from '@/components/research/RelatedTickersStrip';

const queue: Array<() => void> = [];
let running = 0;
function drain() { while (running < 2 && queue.length) { running++; queue.shift()!(); } }
function translate(id: number): Promise<string | null> {
  return new Promise(resolve => {
    queue.push(() => {
      fetch(`/api/news/${id}/translation`, {method:'POST', signal:AbortSignal.timeout(14000)})
        .then(async res => { const data = res.ok ? await res.json() : null; resolve(data?.status === 'translated' && typeof data.text === 'string' ? data.text : null); })
        .catch(() => resolve(null)).finally(() => {running--;drain();});
    });
    drain();
  });
}

export function NewsHeadline({ event }: { event: ResearchNewsEvent }) {
  const t = useT();
  // Con Ajustes → Idioma en inglés no se traduce al español: el titular sale
  // tal cual lo publicó la fuente (antes un titular en inglés se pasaba a español).
  const english = useLocale() === 'en';
  const original = event.original_headline ?? event.title;
  // Traducción parcial cacheada (conserva marcas inglesas): no es un titular
  // en español; se descarta y el original se etiqueta como tal.
  const cachedTranslation = event.headline_translation?.text ?? null;
  const [translated, setTranslated] = useState<string | null>(
    english || !cachedTranslation || hasEnglishMarks(cachedTranslation) ? null : cachedTranslation,
  );
  // El intento de traducción ya resolvió sin texto: el titular que se ve es
  // el original de la fuente y se etiqueta como tal (antes no se decía nada
  // y un titular en inglés parecía contenido en español sin traducir).
  const [translationFailed, setTranslationFailed] = useState(Boolean(!english && cachedTranslation && hasEnglishMarks(cachedTranslation)));
  const ref = useRef<HTMLDivElement>(null);
  const needsTranslation = !english && event.headline_from_source !== false && isTranslatable(original);
  useEffect(() => {
    if (!needsTranslation || translated || !ref.current) return;
    let active = true;
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      observer.disconnect();
      translate(event.id).then(text => {if (active) { if (text && !hasEnglishMarks(text)) setTranslated(text); else setTranslationFailed(true); }});
    });
    observer.observe(ref.current);
    return () => {active=false;observer.disconnect();};
  }, [event.id, needsTranslation, translated]);
  const title = translated ?? newsDisplayTitle(event.title, event.ticker, event.headline_from_source, event.original_headline);
  const sourceHref = safeSourceUrl(event.url);
  return <div ref={ref} className="break-words">
    {sourceHref ? <a className="inline-flex min-h-12 items-center break-words py-1 hover:text-teal-200" href={sourceHref} rel="noreferrer" target="_blank">{title}</a> : title}
    {!translated && needsTranslation && translationFailed ? <p className="mt-1 break-words text-sm leading-6 text-gray-300">{headlineLanguage(original) === 'en' ? <span className="mr-1 rounded border border-gray-700/60 px-1 py-px text-xs font-semibold uppercase">EN</span> : null}{t('researchShared.translate.originalHeadline')}</p> : null}
    {translated ? <><span className="mt-1 block text-sm text-gray-400">{t('researchShared.translate.autoLabel')}</span><details className="mt-1 break-words text-sm leading-6 text-gray-300"><summary className="flex min-h-12 cursor-pointer items-center py-2 text-base">{t('researchShared.translate.viewOriginal')}</summary><p className="mt-1 break-words">{original}</p></details></> : null}
    <RelatedTickersStrip items={event.related_tickers} locale={english ? 'en' : 'es'} />
  </div>;
}
