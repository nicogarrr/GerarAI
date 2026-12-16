import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';

import { CommunityThesisVisibilityFields } from '@/components/research/CommunityThesisVisibilityFields';

function controls() {
  const selector = screen.getByRole('combobox') as HTMLSelectElement;
  const form = selector.form!;
  return {
    form,
    choose: (value: string) => fireEvent.change(selector, { target: { value } }),
    price: (value: string) => fireEvent.change(screen.getByRole('textbox'), { target: { value } }),
    confirm: () => fireEvent.click(screen.getByRole('checkbox')),
    payload: () => Object.fromEntries(new FormData(form)),
  };
}

it.each([false, true])('hay que volver a confirmar al pasar de pago a pública (compact=%s)', (compact) => {
  render(<form><CommunityThesisVisibilityFields compact={compact} /></form>);
  const ui = controls();
  expect(ui.payload()).toEqual({ visibility: 'private' });
  ui.choose('paid');
  ui.price('12,50');
  ui.confirm();
  expect(ui.form.checkValidity()).toBe(true);
  ui.choose('public');
  expect(ui.payload()).toEqual({ visibility: 'public' });
  expect(ui.form.checkValidity()).toBe(false);
  ui.confirm();
  expect(ui.payload()).toEqual({ visibility: 'public', share_confirm: '1' });
  ui.choose('paid');
  expect(ui.payload()).toEqual({ visibility: 'paid', price_eur: '12,50' });
  expect(ui.form.checkValidity()).toBe(false);
});

it.each([false, true])('editar y restaurar el precio no recupera un consentimiento anterior (compact=%s)', (compact) => {
  render(<form><CommunityThesisVisibilityFields compact={compact} initialVisibility="paid" initialPrice="9,50" /></form>);
  const ui = controls();
  ui.confirm();
  ui.price('11,00');
  expect(ui.form.checkValidity()).toBe(false);
  ui.price('9,50');
  expect(screen.getByRole('checkbox')).not.toBeChecked();
  ui.confirm();
  expect(ui.payload()).toEqual({ visibility: 'paid', price_eur: '9,50', share_confirm: '1' });
});

it('al restablecer el alta no arrastra ni el precio ni la confirmación', () => {
  render(<form><CommunityThesisVisibilityFields /><button type="reset">Limpiar</button></form>);
  const ui = controls();
  ui.choose('paid');
  ui.price('8');
  ui.confirm();
  fireEvent.click(screen.getByRole('button'));
  expect(ui.payload()).toEqual({ visibility: 'private' });
  expect(ui.form.checkValidity()).toBe(true);
  ui.choose('public');
  expect(ui.form.checkValidity()).toBe(false);
});

it('conserva la edición ante un render idéntico, no ante una nueva visibilidad guardada', () => {
  const view = (price: string) => (
    <form><CommunityThesisVisibilityFields compact initialVisibility="paid" initialPrice={price} /></form>
  );
  const { rerender } = render(view('9,50'));
  const ui = controls();
  ui.choose('public');
  ui.confirm();
  rerender(view('9,50'));
  expect(ui.payload()).toEqual({ visibility: 'public', share_confirm: '1' });
  rerender(view('12,00'));
  expect(ui.payload()).toEqual({ visibility: 'paid', price_eur: '12,00' });
  expect(ui.form.checkValidity()).toBe(false);
  rerender(<form><CommunityThesisVisibilityFields compact initialVisibility="private" /></form>);
  expect(ui.payload()).toEqual({ visibility: 'private' });
  expect(ui.form.checkValidity()).toBe(true);
});
