'use client';

import { useId, useRef, useState } from 'react';
import { saveThesisInvalidationRules } from '@/lib/actions/research.actions';
import { Button } from '@/components/ui/button';
import { useLocale, useT } from '@/lib/i18n/client';
import {
  CUSTOM_METRIC_PREFIX,
  INVALIDATION_METRICS,
  invalidationMetrics,
  INVALIDATION_OPERATORS,
  describeInvalidationRule,
  parseThreshold,
  type InvalidationOperator,
  type ThesisInvalidationRule,
} from '@/lib/research/thesis-invalidation-rules';

/**
 * Criterios de invalidación MEDIBLES de la tesis. Cada criterio guardado lo
 * vigila el evaluador de alertas: cuando se cumple, llega un aviso (en la app
 * y por Telegram si está configurado). Se conservan al regenerar la tesis.
 */
export default function ThesisInvalidationRulesForm({
  ticker,
  initialRules,
}: {
  ticker: string;
  initialRules: ThesisInvalidationRule[];
}) {
  const t = useT();
  const locale = useLocale();
  const metrics = invalidationMetrics(locale);
  const [rules, setRules] = useState<ThesisInvalidationRule[]>(initialRules);
  const [metric, setMetric] = useState<string>(INVALIDATION_METRICS[1].value);
  const [customMetric, setCustomMetric] = useState('');
  const [operator, setOperator] = useState<InvalidationOperator>('<');
  const [threshold, setThreshold] = useState('');
  const [description, setDescription] = useState('');
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Campo al que apunta el error de validación (aria-invalid + aria-describedby + foco).
  const [errorField, setErrorField] = useState<'threshold' | 'name' | null>(null);
  const errorId = useId();
  const thresholdRef = useRef<HTMLInputElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  const persist = async (next: ThesisInvalidationRule[]) => {
    if (pending) return;
    setPending(true);
    setError(null);
    setErrorField(null);
    setMessage(null);
    let result: Awaited<ReturnType<typeof saveThesisInvalidationRules>>;
    try {
      result = await saveThesisInvalidationRules(ticker, next);
    } catch {
      // Sin esto, un fallo de red dejaba el formulario bloqueado en «Guardando…» para siempre.
      setPending(false);
      setError(t('research.thesisInvalidation.saveFailed'));
      return false;
    }
    setPending(false);
    if (!result.ok) {
      setError(result.error);
      return false;
    }
    setRules(next);
    setMessage(
      result.count === 0
        ? t('research.thesisInvalidation.none')
        : result.count === 1
          ? t('research.thesisInvalidation.savedOne')
          : t('research.thesisInvalidation.savedMany', { count: result.count }),
    );
    return true;
  };

  const add = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = parseThreshold(threshold);
    setErrorField(null);
    if (value === null) {
      setError(t('research.thesisInvalidation.thresholdInvalid'));
      setErrorField('threshold');
      thresholdRef.current?.focus();
      return;
    }
    const fullMetric = metric === CUSTOM_METRIC_PREFIX ? `${CUSTOM_METRIC_PREFIX}${customMetric.trim()}` : metric;
    if (fullMetric === CUSTOM_METRIC_PREFIX) {
      setError(t('research.thesisInvalidation.metricNameRequired'));
      setErrorField('name');
      nameRef.current?.focus();
      return;
    }
    const rule: ThesisInvalidationRule = {
      metric: fullMetric,
      operator,
      threshold: value,
      description: description.trim() || null,
    };
    if (await persist([...rules, rule])) {
      setThreshold('');
      setDescription('');
    }
  };

  const remove = (index: number) => persist(rules.filter((_, i) => i !== index));

  const selected = metrics.find((item) => item.value === metric);
  const inputClass = 'mt-1 min-h-[44px] w-full rounded border border-gray-700 bg-gray-950 px-2 py-1.5 text-base text-gray-100 sm:min-h-0 sm:text-sm';

  return (
    <div className="mt-3 border-t border-red-900/40 pt-3">
      <h4 className="text-xs font-semibold text-red-200">{t('research.thesisInvalidation.title')}</h4>
      {rules.length > 0 ? (
        <ul className="mt-2 space-y-1.5 text-sm text-gray-300">
          {rules.map((rule, index) => (
            <li key={`${rule.metric}-${rule.operator}-${rule.threshold}-${index}`} className="flex items-start justify-between gap-2">
              <span>
                <span className="font-mono text-xs text-red-200">{describeInvalidationRule(rule, locale)}</span>
                {rule.description ? <span className="text-gray-400"> · {rule.description}</span> : null}
              </span>
              <button
                type="button"
                onClick={() => remove(index)}
                disabled={pending}
                className="min-h-[44px] min-w-[44px] shrink-0 text-center text-xs text-gray-500 underline hover:text-red-300 disabled:opacity-50 sm:min-h-0"
                aria-label={t('research.thesisInvalidation.removeAria', { rule: describeInvalidationRule(rule, locale) })}
              >
                {t('research.thesisInvalidation.remove')}
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-xs text-gray-500">
          {t('research.thesisInvalidation.empty')}
        </p>
      )}
      <details className="mt-2">
        <summary className="min-h-11 cursor-pointer py-2 text-xs text-red-300 sm:min-h-10">{t('research.thesisInvalidation.add')}</summary>
        <form aria-label={t('research.thesisInvalidation.formAria')} onSubmit={add} className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <label className="col-span-2 text-xs text-gray-300 sm:col-span-1">{t('research.thesisInvalidation.metric')}
            <select value={metric} onChange={(e) => setMetric(e.target.value)} className={inputClass}>
              {metrics.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          {metric === CUSTOM_METRIC_PREFIX ? (
            <label className="col-span-2 text-xs text-gray-300 sm:col-span-1">{t('research.thesisInvalidation.name')}
              <input ref={nameRef} aria-invalid={errorField === 'name' || undefined} aria-describedby={errorField === 'name' ? errorId : undefined} value={customMetric} onChange={(e) => setCustomMetric(e.target.value)} maxLength={120} placeholder="roic" className={inputClass} />
            </label>
          ) : null}
          <label className="text-xs text-gray-300">{t('research.thesisInvalidation.operator')}
            <select value={operator} onChange={(e) => setOperator(e.target.value as InvalidationOperator)} className={inputClass}>
              {INVALIDATION_OPERATORS.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          <label className="text-xs text-gray-300">{t('research.thesisInvalidation.threshold')}
            <input ref={thresholdRef} aria-invalid={errorField === 'threshold' || undefined} aria-describedby={errorField === 'threshold' ? errorId : undefined} value={threshold} onChange={(e) => setThreshold(e.target.value)} inputMode="decimal" required placeholder="-10" className={inputClass} />
          </label>
          <label className="col-span-2 text-xs text-gray-300 sm:col-span-4">{t('research.thesisInvalidation.description')}
            <input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={300} placeholder={t('research.thesisInvalidation.descriptionPlaceholder')} className={inputClass} />
          </label>
          {selected ? <p className="col-span-2 text-xs leading-5 text-gray-500 sm:col-span-4">{selected.hint}</p> : null}
          <div className="col-span-2 sm:col-span-4">
            <Button type="submit" size="sm" disabled={pending}>{pending ? t('research.thesisInvalidation.saving') : t('research.thesisInvalidation.save')}</Button>
          </div>
        </form>
      </details>
      {message ? <p className="mt-2 text-xs text-teal-300" role="status">{message}</p> : null}
      {error ? <p id={errorId} className="mt-2 text-xs text-red-300" role="alert">{error}</p> : null}
    </div>
  );
}
