'use client';

import { useState } from 'react';

import { useT } from '@/lib/i18n/client';
import { updateTradingHorizon } from '@/lib/actions/horizon.actions';
import { TRADING_HORIZONS, isTradingHorizon, type TradingHorizon } from '@/lib/profile/horizon';

/**
 * Horizonte de inversión: intradía, corto, medio o largo plazo. Solo ajusta
 * valores por defecto (rango de gráfico, cadencia); ningún módulo se oculta.
 */
export default function HorizonForm({ initial }: { initial: string | null }) {
  const t = useT();
  const [current, setCurrent] = useState<TradingHorizon | null>(isTradingHorizon(initial) ? initial : null);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  const choose = async (horizon: TradingHorizon) => {
    if (pending || horizon === current) return;
    setPending(true);
    setMessage(null);
    try {
      const result = await updateTradingHorizon(horizon);
      if (result.ok) {
        setCurrent(result.horizon);
        setMessage({ kind: 'ok', text: t('settings.horizon.saved') });
      } else {
        setMessage({ kind: 'error', text: result.message });
      }
    } catch {
      setMessage({ kind: 'error', text: t('errors.mutationFailed') });
    } finally {
      setPending(false);
    }
  };

  return (
    <div data-testid="horizon-form">
      <div className="flex flex-wrap gap-2" role="group" aria-label={t('settings.horizon.title')}>
        {TRADING_HORIZONS.map((horizon) => (
          <button
            key={horizon}
            type="button"
            disabled={pending}
            aria-pressed={current === horizon}
            onClick={() => void choose(horizon)}
            className={current === horizon
              ? 'rounded-lg border border-nav-active bg-nav-active/10 px-3 py-2 text-sm font-medium text-chrome-level'
              : 'rounded-lg border border-choice-border px-3 py-2 text-sm text-chrome-ink hover:border-muted-foreground'}
          >
            {t(`settings.horizon.options.${horizon}`)}
          </button>
        ))}
      </div>
      <p className="mt-3 text-sm text-foreground">{t('settings.horizon.note')}</p>
      {message ? (
        <p className={message.kind === 'ok' ? 'mt-2 text-sm text-accent-ink' : 'mt-2 text-sm text-feedback-error-ink'} role="status">
          {message.text}
        </p>
      ) : null}
    </div>
  );
}
