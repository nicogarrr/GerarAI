'use client';

import { useState } from 'react';
import { Save } from 'lucide-react';

import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { createSavedScreenResult } from '@/lib/actions/research-tools.actions';
import { useT } from '@/lib/i18n/client';

export type SaveFilterValues = {
  name: string;
  left: string;
  operator: string;
  right: string;
  rankingFormula?: string | null;
  rankingDirection?: string | null;
  /** Universo de la corrida que se guarda: sin esto, guardar un filtro
   *  de solo Seguimiento lo convertía en todo el universo. */
  universe?: string | null;
};

/**
 * Guarda como pantalla una consulta ya ejecutada (ad-hoc o preset) con el
 * mismo action que el constructor: un criterio. Antes era un solo clic y el
 * guardado no enviaba `alerts_enabled`, así que `createSavedScreen` lo
 * interpretaba como `false` y el filtro quedaba con los avisos apagados en
 * silencio. Ahora el clic abre la confirmación: qué se guarda, la ayuda de
 * avisos (un único aviso agregado por screener y día) y la pregunta por los
 * avisos, desmarcada por defecto como en el constructor. Al guardar, el
 * mensaje de éxito dice si los avisos quedaron activados o desactivados.
 */
export function SaveFilterForm({ values, label, successMessage, compact = false }: {
  values: SaveFilterValues;
  label: string;
  successMessage: string;
  compact?: boolean;
}) {
  const t = useT();
  const [confirming, setConfirming] = useState(false);
  async function saveFilter(formData: FormData) {
    const result = await createSavedScreenResult(formData);
    if (!result.ok) return result;
    // Report what was in the payload that succeeded, not the current UI state.
    return {
      ...result,
      message: formData.get('alerts_enabled') === 'on'
        ? t('screener.screens.savedOkWithAlerts')
        : t('screener.screens.savedOkNoAlerts'),
    };
  }

  if (!confirming) {
    return (
      <Button
        className={compact ? 'min-h-11 rounded-full px-3 text-xs' : 'min-h-11'}
        size="sm"
        type="button"
        variant="outline"
        onClick={() => setConfirming(true)}
      >
        <Save aria-hidden="true" className="h-4 w-4" />{label}
      </Button>
    );
  }

  return (
    <div className="rounded-lg border border-gray-700/60 bg-surface-2/40 p-3">
      <p className="text-sm text-gray-200">{t('screener.screens.saveThisFilterConfirm', { name: values.name })}</p>
      <p className="mt-1 text-xs text-gray-400">{t('screener.screens.newMatchesHelp')}</p>
      <MutationForm action={saveFilter} aria-label={label} className="mt-3 grid gap-3" successMessage={successMessage} showSuccessInline>
        <input type="hidden" name="name" value={values.name} />
        <input type="hidden" name="left" value={values.left} />
        <input type="hidden" name="operator" value={values.operator} />
        <input type="hidden" name="right" value={values.right} />
        <input type="hidden" name="ranking_formula" value={values.rankingFormula ?? ''} />
        <input type="hidden" name="ranking_direction" value={values.rankingDirection === 'asc' ? 'asc' : 'desc'} />
        <input type="hidden" name="universe" value={values.universe === 'watchlist' ? 'watchlist' : 'all'} />
        <label className="flex min-h-11 items-center gap-2 text-sm text-gray-200">
          <input
            type="checkbox"
            name="alerts_enabled"
            className="size-5 accent-teal-400"
          />
          {t('screener.screens.notify')}
        </label>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" size="sm" className="min-h-11">
            <Save aria-hidden="true" className="h-4 w-4" />{t('screener.screens.saveFilter')}
          </Button>
          <Button type="button" size="sm" variant="outline" className="min-h-11" onClick={() => setConfirming(false)}>
            {t('common.actions.cancel')}
          </Button>
        </div>
      </MutationForm>
    </div>
  );
}
