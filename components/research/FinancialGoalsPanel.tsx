'use client';

import { useEffect, useState } from 'react';

import {
  createFinancialGoal, deleteFinancialGoal, getFinancialGoals,
  updateFinancialGoal, type FinancialGoal,
} from '@/lib/actions/shared-lists.actions';
import { useFormat, useT } from '@/lib/i18n/client';

const input = 'min-h-11 w-full rounded-lg border border-gray-700 bg-surface-0 px-3 text-base text-gray-100 placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400';
const primary = 'inline-flex min-h-11 items-center justify-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50';
const ghost = 'inline-flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-300 hover:bg-surface-2 hover:text-teal-200 disabled:opacity-50';

export function FinancialGoalsPanel() {
  const t = useT();
  const f = useFormat();
  const [goals, setGoals] = useState<FinancialGoal[] | null>(null);
  const [title, setTitle] = useState('');
  const [target, setTarget] = useState('');
  const [current, setCurrent] = useState('');
  const [date, setDate] = useState('');
  const [updates, setUpdates] = useState<Record<number, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);

  async function refresh() {
    // Sin timeout ni catch, una accion que cuelga o rechaza dejaba el
    // panel en «Cargando...» para siempre. A los 12 s (o al fallar) se
    // declara el error y se ofrece reintento; nunca carga indefinida.
    setLoadFailed(false);
    try {
      const result = await Promise.race([
        getFinancialGoals(),
        new Promise<never>((_, reject) =>
          setTimeout(() => reject(new Error('goals timeout')), 12_000)),
      ]);
      setGoals(result.ok ? result.data : null);
      if (!result.ok) {
        setLoadFailed(true);
        setNotice(t('research.goals.unavailable'));
      }
    } catch {
      setGoals(null);
      setLoadFailed(true);
      setNotice(t('research.goals.unavailable'));
    }
  }
  useEffect(() => { void refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function create() {
    const targetAmount = Number(target.replace(',', '.'));
    const currentAmount = current ? Number(current.replace(',', '.')) : 0;
    if (!title.trim() || !(targetAmount > 0) || currentAmount < 0 || busy) return;
    setBusy(true);
    const result = await createFinancialGoal({
      title: title.trim(), target_amount: targetAmount,
      current_amount: currentAmount, target_date: date || null,
    });
    setBusy(false);
    if (!result.ok) {
      setNotice(t('research.goals.unavailable'));
      return;
    }
    setTitle(''); setTarget(''); setCurrent(''); setDate('');
    void refresh();
  }

  const money = (value: number, currency: string) =>
    f.formatMoney(value, currency, { maximumFractionDigits: 0 });

  const isEmpty = goals !== null && goals.length === 0;
  return (
    <section aria-labelledby="financial-goals-title" className={isEmpty ? 'space-y-2' : 'space-y-4'}>
      <div>
        {/* Sin objetivos, una sola fila: título y vacío juntos, sin
            descripción ni bloque fantasma ocupando la pantalla. */}
        <h2 id="financial-goals-title" className="flex flex-wrap items-baseline gap-x-2 text-base font-semibold text-gray-100">
          {t('research.goals.title')}
          {goals !== null && goals.length > 0 ? (
            <span className="text-sm font-normal tabular-nums text-gray-400">({goals.length})</span>
          ) : null}
          {isEmpty ? (
            <span className="text-sm font-normal text-gray-400">{t('research.goals.empty')}</span>
          ) : null}
        </h2>
        {goals !== null && goals.length > 0 ? (
          <p className="mt-1 text-sm text-gray-400">{t('research.goals.description')}</p>
        ) : null}
        {/* El aviso va fuera del alta plegada: dentro, un fallo de lectura
            quedaba invisible y el panel parecia simplemente vacio. */}
        {notice ? <p role="status" className="mt-1 text-sm text-teal-300">{notice}</p> : null}
        {/* Cargando no es vacio: sin esto el panel era solo el titulo y
            parecia que no habia objetivos ni forma de crearlos. */}
        {goals === null && !loadFailed ? (
          <p role="status" aria-busy="true" data-testid="goals-loading" className="mt-1 text-sm text-gray-400">
            {t('common.states.loading')}
          </p>
        ) : null}
        {loadFailed ? (
          <button type="button" className={ghost} data-testid="goals-retry"
            onClick={() => { void refresh(); }}>
            {t('common.actions.retry')}
          </button>
        ) : null}
      </div>
      {goals === null || goals.length === 0 ? null : (
        <ul className="grid gap-3">
          {goals.map((goal) => {
            const pct = goal.progress_pct ?? 0;
            return (
              <li key={goal.id} className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-base font-semibold text-gray-100">{goal.title}</span>
                  <span data-private-amount className="text-sm tabular-nums text-gray-300">
                    {t('research.goals.progress', {
                      current: money(goal.current_amount, goal.currency),
                      target: money(goal.target_amount, goal.currency),
                      pct: f.formatNumber(pct, { maximumFractionDigits: 1 }),
                    })}
                  </span>
                </div>
                <div
                  className="mt-2 h-2 overflow-hidden rounded-full bg-surface-2"
                  role="progressbar" aria-valuenow={Math.min(100, Math.max(0, pct))}
                  aria-valuemin={0} aria-valuemax={100} aria-label={goal.title}
                >
                  <div className="h-full bg-teal-500"
                    style={{ width: `${Math.min(100, Math.max(0, pct))}%` }} />
                </div>
                {goal.target_date && (
                  <p className="mt-1 text-xs text-gray-400">
                    {t('research.goals.byDate', {
                      date: f.formatUserDate(goal.target_date, { dateStyle: 'medium' }, goal.target_date),
                    })}
                  </p>
                )}
                <div className="mt-2 flex flex-wrap items-end gap-2">
                  <label className="text-sm text-gray-300">
                    {t('research.goals.updateLabel')}
                    <input
                      className={input} inputMode="decimal"
                      value={updates[goal.id] ?? ''}
                      onChange={(event) => setUpdates({
                        ...updates, [goal.id]: event.target.value,
                      })}
                    />
                  </label>
                  <button
                    type="button" className={ghost}
                    onClick={async () => {
                      const value = Number((updates[goal.id] ?? '').replace(',', '.'));
                      if (!(value >= 0)) return;
                      const result = await updateFinancialGoal(goal.id, value);
                      if (result.ok) void refresh();
                      else setNotice(t('research.goals.unavailable'));
                    }}
                  >
                    {t('research.goals.update')}
                  </button>
                  <button
                    type="button" className={ghost}
                    onClick={async () => {
                      const result = await deleteFinancialGoal(goal.id);
                      if (result.ok) void refresh();
                      else setNotice(t('research.goals.unavailable'));
                    }}
                  >
                    {t('research.goals.delete')}
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {/* El alta va plegada: un formulario de 4 campos siempre abierto
          dominaba Estrategia incluso sin objetivos. Un toque lo abre. */}
      <details className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-2" data-testid="goals-create-details">
        <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
          {t('research.goals.create')}
        </summary>
      <form
        className="grid gap-3 pb-2 pt-1 sm:grid-cols-2"
        onSubmit={(event) => { event.preventDefault(); void create(); }}
      >
        <label className="text-sm text-gray-300">
          {t('research.goals.titleLabel')}
          <input className={input} value={title} maxLength={120} required
            placeholder={t('research.goals.titlePlaceholder')}
            onChange={(event) => setTitle(event.target.value)} />
        </label>
        <label className="text-sm text-gray-300">
          {t('research.goals.targetLabel')}
          <input className={input} inputMode="decimal" value={target} required
            onChange={(event) => setTarget(event.target.value)} />
        </label>
        <label className="text-sm text-gray-300">
          {t('research.goals.currentLabel')}
          <input className={input} inputMode="decimal" value={current}
            onChange={(event) => setCurrent(event.target.value)} />
        </label>
        <label className="text-sm text-gray-300">
          {t('research.goals.dateLabel')}
          <input className={input} type="date" value={date}
            onChange={(event) => setDate(event.target.value)} />
        </label>
        <button type="submit" className={primary} disabled={busy || !title.trim() || !target}>
          {t('research.goals.create')}
        </button>
      </form>
      </details>
    </section>
  );
}
