'use client';

import { useEffect, useRef, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { AiAvailabilityNotice, useAiAvailability } from '@/components/ai/AiAvailabilityNotice';
import { Button } from '@/components/ui/button';
import { inferThesisInputs, type InferThesisInputsResult } from '@/lib/actions/research.actions';
import { showErrorToast } from '@/lib/toast';
import { useFormat, useT } from '@/lib/i18n/client';
import type { Locale } from '@/lib/i18n/locale';
import { frameworkTerm } from '@/lib/research/framework-terms';
import { metricLabel } from '@/lib/research/metric-labels';
import { safeHttpUrl } from '@/lib/safe-http-url';

/**
 * Botón «Inferencia cerebro» del bloque DATOS PENDIENTES: el cerebro estima
 * los inputs pendientes de la fórmula con lo ya recopilado de la empresa.
 * Cada dato inferido queda marcado como estimado con su base y su fuente; lo
 * que no tiene base suficiente sigue pendiente y nunca se inventa. No
 * regenera ni publica nada: la tesis se regenera después como siempre.
 */
export default function InferInputsButton({
  ticker,
  locale,
}: {
  ticker: string;
  /**
   * Idioma para el rótulo de cada input. Se pasa el locale (serializable) y no
   * una función: ThesisMemo es server component y una función como prop de un
   * client component rompe el render RSC (React #441).
   */
  locale: Locale;
}) {
  const t = useT();
  const fmt = useFormat();
  // A16 cerebro (F-9 de A15): la inferencia usa la cadena de análisis
  // (create_llm_provider en declared_input_inference_service), pero el
  // botón no estaba tras la puerta de disponibilidad: en pausa por cuota
  // el usuario pulsaba y recibía el 503 del backend en vez del aviso de
  // pausa con fecha de renovación que sí muestran tesis/debate/chat.
  const availability = useAiAvailability('analysis');
  const formatKey = (key: string) => frameworkTerm(key, locale) ?? metricLabel(key, locale);
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [result, setResult] = useState<InferThesisInputsResult | null>(null);
  // Reintentar desde el toast relanza la inferencia; la referencia apunta al
  // run del último render para que la guarda de busy vea el pending actual.
  const runRef = useRef<() => Promise<void>>(async () => {});

  const run = async () => {
    // El Reintentar del toast puede llegar con una inferencia en curso.
    if (pending) return;
    if (!availability.canStart) return;
    if (!await availability.refresh()) return;
    try {
      const next = await inferThesisInputs(ticker);
      setResult(next);
      if (next.inferred.length > 0) {
        toast.success(
          next.pending.length > 0
            ? t('research.memo.inferInputsPartial', {
                inferred: next.inferred.length,
                pending: next.pending.length,
              })
            : t('research.memo.inferInputsOk', { count: next.inferred.length }),
        );
      } else {
        toast.warning(t('research.memo.inferInputsNone'));
      }
      router.refresh();
    } catch (error) {
      showErrorToast(error, { onRetry: () => startTransition(() => runRef.current()) });
    }
  };
  useEffect(() => {
    runRef.current = run;
  });

  return (
    <div className="grid gap-2">
      {!availability.canStart ? <AiAvailabilityNotice availability={availability} /> : null}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={pending || !availability.canStart}
        aria-busy={pending}
        onClick={() => startTransition(run)}
      >
        <BrainGlassesIcon className={pending ? 'h-4 w-4 animate-pulse' : 'h-4 w-4'} />
        {pending ? t('research.memo.inferInputsBusy') : t('research.memo.inferInputs')}
      </Button>
      {result && result.inferred.length > 0 ? (
        <div role="status" className="grid gap-1.5">
          <p className="text-xs font-medium uppercase tracking-wide text-teal-300">
            {t('research.memo.inferInputsResultTitle')}
          </p>
          <ul className="grid gap-1.5">
            {result.inferred.map((item) => (
              <li key={item.inputKey} className="rounded-md border border-teal-900/60 bg-teal-950/20 p-2 text-xs leading-5 text-gray-300">
                <span className="font-medium text-gray-200">{formatKey(item.inputKey)}: {item.unit === '%' || item.unit === 'ratio' ? fmt.formatPercent(item.unit === '%' ? item.value : item.value, { fromRatio: item.unit !== '%', digits: 1 }) : fmt.formatNumber(item.value, { maximumFractionDigits: 4 })}</span>
                {' '}
                <span className="text-gray-500">({item.unit})</span>
                <p className="mt-0.5 text-gray-400">{item.base}</p>
                {item.sourceUrls.length > 0 ? (
                  <a
                    className="mt-0.5 inline-block text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200"
                    href={safeHttpUrl(item.sourceUrls[0]) ?? undefined}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {t('research.memo.source')}
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {result && result.inferred.length === 0 ? (
        <p role="status" className="max-w-xs text-xs leading-5 text-gray-400">
          {t('research.memo.inferInputsNone')}
        </p>
      ) : null}
    </div>
  );
}
