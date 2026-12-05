import { Save } from 'lucide-react';

import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { createSavedScreenResult } from '@/lib/actions/research-tools.actions';

export type SaveFilterValues = {
  name: string;
  left: string;
  operator: string;
  right: string;
  rankingFormula?: string | null;
  rankingDirection?: string | null;
};

/**
 * Guarda como pantalla una consulta ya ejecutada (ad-hoc o preset) con el
 * mismo action que el constructor: un criterio, sin alertas. El nombre es
 * el del filtro y se edita después en «Editar o eliminar».
 */
export function SaveFilterForm({ values, label, successMessage, compact = false }: {
  values: SaveFilterValues;
  label: string;
  successMessage: string;
  compact?: boolean;
}) {
  return (
    <MutationForm action={createSavedScreenResult} aria-label={label} className="inline-flex" successMessage={successMessage} showSuccessInline>
      <input type="hidden" name="name" value={values.name} />
      <input type="hidden" name="left" value={values.left} />
      <input type="hidden" name="operator" value={values.operator} />
      <input type="hidden" name="right" value={values.right} />
      <input type="hidden" name="ranking_formula" value={values.rankingFormula ?? ''} />
      <input type="hidden" name="ranking_direction" value={values.rankingDirection === 'asc' ? 'asc' : 'desc'} />
      <Button className={compact ? 'min-h-11 rounded-full px-3 text-xs' : 'min-h-11'} size="sm" type="submit" variant="outline">
        <Save aria-hidden="true" className="h-4 w-4" />{label}
      </Button>
    </MutationForm>
  );
}
