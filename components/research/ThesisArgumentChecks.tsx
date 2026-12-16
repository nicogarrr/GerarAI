'use client';

import { useEffect, useId, useState } from 'react';
import {
  createThesisArgument,
  deleteThesisArgument,
  listThesisArguments,
  updateThesisArgument,
  type ThesisArgumentsResult,
} from '@/lib/actions/thesis-arguments.actions';
import { Button } from '@/components/ui/button';
import { useLocale, useT } from '@/lib/i18n/client';
import { intlLocale } from '@/lib/i18n/locale';
import {
  ARGUMENT_STATUSES,
  toInput,
  type ArgumentSide,
  type ArgumentStatus,
  type ThesisArgument,
} from '@/lib/research/thesis-arguments';
import { safeHttpUrl } from '@/lib/safe-http-url';

const EMPTY = {
  side: 'bull' as ArgumentSide,
  argument: '',
  test_metric: '',
  status: 'no_evaluable' as ArgumentStatus,
  source_url: '',
  source_date: '',
  what_to_watch: '',
  next_check_date: '',
};

const STATUS_TONE: Record<ArgumentStatus, string> = {
  holding: 'border-teal-700 text-teal-300',
  weakening: 'border-gray-700 text-gray-400',
  faded: 'border-red-800 text-red-300',
  no_evaluable: 'border-gray-700 text-gray-400',
};

/**
 * Argumentos bull/bear de la tesis con su estado. Un estado de seguimiento exige una prueba
 * medible, una fuente https y una fecha no futura: sin eso el backend lo deja en «no evaluable».
 */
export default function ThesisArgumentChecks({ ticker }: { ticker: string }) {
  const t = useT();
  const nativeLang = intlLocale(useLocale());
  const [items, setItems] = useState<ThesisArgument[] | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const errorId = useId();
  const statusLabel = (status: ArgumentStatus) => {
    switch (status) {
      case 'holding': return t('research.thesisArguments.status.holding');
      case 'weakening': return t('research.thesisArguments.status.weakening');
      case 'faded': return t('research.thesisArguments.status.faded');
      default: return t('research.thesisArguments.status.no_evaluable');
    }
  };

  const apply = (result: ThesisArgumentsResult, done?: string | ((items: ThesisArgument[]) => string)) => {
    if (!result.ok) {
      setError(result.error);
      return false;
    }
    setItems(result.items);
    setError(null);
    setMessage(typeof done === 'function' ? done(result.items) : (done ?? null));
    return true;
  };

  const guarded = async (call: () => Promise<ThesisArgumentsResult>, done?: string | ((items: ThesisArgument[]) => string)) => {
    if (pending) return false;
    setPending(true);
    setMessage(null);
    let ok = false;
    try {
      ok = apply(await call(), done);
    } catch {
      setError(t('research.thesisArguments.failed'));
    }
    setPending(false);
    return ok;
  };

  useEffect(() => {
    let alive = true;
    listThesisArguments(ticker)
      .then((result) => {
        if (!alive) return;
        if (result.ok) setItems(result.items);
        else {
          setItems([]);
          setError(result.error);
        }
      })
      .catch(() => {
        if (!alive) return;
        setItems([]);
        setError(t('research.thesisArguments.loadFailed'));
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ticker]);

  const add = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!form.argument.trim()) {
      setError(t('research.thesisArguments.argumentRequired'));
      return;
    }
    const before = new Set((items ?? []).map((item) => item.id));
    const requested = form.status;
    // El servidor puede degradar el estado pedido a «no evaluable»: se avisa en vez de decir solo «guardado».
    const done = (next: ThesisArgument[]) => {
      const created = next.find((item) => !before.has(item.id));
      return created && created.status !== requested ? t('research.thesisArguments.degraded') : t('research.thesisArguments.saved');
    };
    if (await guarded(() => createThesisArgument(ticker, toInput(form)), done)) {
      setForm(EMPTY);
    }
  };

  const changeStatus = (item: ThesisArgument, status: ArgumentStatus) =>
    guarded(
      () =>
        updateThesisArgument(ticker, item.id, {
          side: item.side,
          argument: item.argument,
          test_metric: item.test_metric,
          status,
          source_url: item.source_url,
          source_date: item.source_date,
          what_to_watch: item.what_to_watch,
          next_check_date: item.next_check_date,
        }),
      (next) =>
        next.find((row) => row.id === item.id)?.status === status
          ? t('research.thesisArguments.updated')
          : t('research.thesisArguments.degraded'),
    );

  const inputClass = 'mt-1 min-h-[44px] w-full rounded border border-gray-700 bg-gray-950 px-2 py-1.5 text-base text-gray-100 sm:min-h-0 sm:text-sm';
  const set = (key: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  const renderSide = (side: ArgumentSide) => {
    const rows = (items ?? []).filter((item) => item.side === side);
    return (
      <div>
        <h5 className="text-xs font-semibold text-gray-300">{t(`research.thesisArguments.side.${side}`)}</h5>
        {rows.length === 0 ? (
          <p className="mt-1 text-xs text-gray-500">{t('research.thesisArguments.emptySide')}</p>
        ) : (
          <ul className="mt-2 space-y-2">
            {rows.map((item) => (
              <li key={item.id} className="rounded border border-gray-800 bg-gray-950/50 p-3 text-sm text-gray-200">
                <p>{item.argument}</p>
                <p className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                  <span className={`rounded border px-1.5 py-0.5 ${STATUS_TONE[item.status]}`}>
                    {statusLabel(item.status)}
                  </span>
                  {item.review === 'vencida' ? (
                    <span className="rounded border border-red-800 px-1.5 py-0.5 text-red-300">
                      {t('research.thesisArguments.review.vencida', { date: item.next_check_date ?? '' })}
                    </span>
                  ) : item.next_check_date ? (
                    <span className="text-gray-400">{t('research.thesisArguments.review.al_dia', { date: item.next_check_date })}</span>
                  ) : (
                    <span className="text-gray-500">{t('research.thesisArguments.review.sin_fecha')}</span>
                  )}
                </p>
                {item.test_metric ? (
                  <p className="mt-1 text-xs text-gray-400">{t('research.thesisArguments.test')}: {item.test_metric}</p>
                ) : null}
                {item.what_to_watch ? (
                  <p className="mt-1 text-xs text-gray-400">{t('research.thesisArguments.watch')}: {item.what_to_watch}</p>
                ) : null}
                {item.source_url ? (
                  <p className="mt-1 text-xs">
                    <a href={safeHttpUrl(item.source_url) ?? undefined} target="_blank" rel="noopener noreferrer" className="text-teal-300 underline">
                      {t('research.thesisArguments.source')}
                    </a>
                    {item.source_date ? <span className="text-gray-500"> · {item.source_date}</span> : null}
                  </p>
                ) : null}
                <div className="mt-2 flex items-end justify-between gap-2">
                  <label className="text-xs text-gray-400">
                    {t('research.thesisArguments.statusLabel')}
                    <select
                      value={item.status}
                      disabled={pending}
                      onChange={(e) => changeStatus(item, e.target.value as ArgumentStatus)}
                      className={inputClass}
                    >
                      {ARGUMENT_STATUSES.map((s) => (
                        <option key={s} value={s}>{statusLabel(s)}</option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => guarded(() => deleteThesisArgument(ticker, item.id), t('research.thesisArguments.removed'))}
                    aria-label={t('research.thesisArguments.removeAria', { argument: item.argument })}
                    className="min-h-[44px] min-w-[44px] shrink-0 text-center text-xs text-gray-500 underline hover:text-red-300 disabled:opacity-50 sm:min-h-0"
                  >
                    {t('research.thesisArguments.remove')}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    );
  };

  return (
    <section className="rounded-lg border border-gray-800 bg-gray-900/40 p-4" aria-label={t('research.thesisArguments.title')}>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-400">{t('research.thesisArguments.title')}</h3>
      <p className="mt-1 text-xs leading-5 text-gray-500">{t('research.thesisArguments.intro')}</p>
      {items === null ? (
        <p role="status" className="mt-3 text-xs text-gray-500">{t('research.thesisArguments.loading')}</p>
      ) : (
        <div className="mt-3 grid gap-4 sm:grid-cols-2">
          {renderSide('bull')}
          {renderSide('bear')}
        </div>
      )}
      <details className="mt-3">
        <summary className="min-h-11 cursor-pointer py-2 text-xs text-teal-300 sm:min-h-10">{t('research.thesisArguments.add')}</summary>
        <form aria-label={t('research.thesisArguments.formAria')} onSubmit={add} className="mt-2 grid grid-cols-2 gap-2">
          <label className="text-xs text-gray-300">{t('research.thesisArguments.sideLabel')}
            <select value={form.side} onChange={set('side')} className={inputClass}>
              <option value="bull">{t('research.thesisArguments.side.bull')}</option>
              <option value="bear">{t('research.thesisArguments.side.bear')}</option>
            </select>
          </label>
          <label className="text-xs text-gray-300">{t('research.thesisArguments.statusLabel')}
            <select value={form.status} onChange={set('status')} className={inputClass}>
              {ARGUMENT_STATUSES.map((s) => (
                <option key={s} value={s}>{statusLabel(s)}</option>
              ))}
            </select>
          </label>
          <label className="col-span-2 text-xs text-gray-300">{t('research.thesisArguments.argument')}
            <textarea value={form.argument} onChange={set('argument')} maxLength={2000} rows={3} aria-invalid={error && !form.argument.trim() ? true : undefined} aria-describedby={error ? errorId : undefined} className={inputClass} />
          </label>
          <label className="col-span-2 text-xs text-gray-300">{t('research.thesisArguments.test')}
            <input value={form.test_metric} onChange={set('test_metric')} maxLength={1000} placeholder={t('research.thesisArguments.testPlaceholder')} className={inputClass} />
          </label>
          <label className="col-span-2 text-xs text-gray-300">{t('research.thesisArguments.sourceUrl')}
            <input value={form.source_url} onChange={set('source_url')} maxLength={500} inputMode="url" placeholder="https://" className={inputClass} />
          </label>
          <label className="text-xs text-gray-300">{t('research.thesisArguments.sourceDate')} ({t('research.thesisArguments.dateHint')})
            <input type="date" lang={nativeLang} value={form.source_date} onChange={set('source_date')} className={inputClass} />
          </label>
          <label className="text-xs text-gray-300">{t('research.thesisArguments.nextCheck')} ({t('research.thesisArguments.dateHint')})
            <input type="date" lang={nativeLang} value={form.next_check_date} onChange={set('next_check_date')} className={inputClass} />
          </label>
          <label className="col-span-2 text-xs text-gray-300">{t('research.thesisArguments.watch')}
            <input value={form.what_to_watch} onChange={set('what_to_watch')} maxLength={1000} className={inputClass} />
          </label>
          <p className="col-span-2 text-xs leading-5 text-gray-500">{t('research.thesisArguments.rule')}</p>
          <div className="col-span-2">
            <Button type="submit" size="sm" disabled={pending}>
              {pending ? t('research.thesisArguments.saving') : t('research.thesisArguments.save')}
            </Button>
          </div>
        </form>
      </details>
      {message ? <p className="mt-2 text-xs text-teal-300" role="status">{message}</p> : null}
      {error ? <p id={errorId} className="mt-2 text-xs text-red-300" role="alert">{error}</p> : null}
    </section>
  );
}
