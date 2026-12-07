import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { coerceArguments, safeHttpsUrl, toInput, type ThesisArgument } from '@/lib/research/thesis-arguments';

const mocks = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn() }));
vi.mock('@/lib/actions/thesis-arguments.actions', () => ({
  listThesisArguments: mocks.list,
  createThesisArgument: mocks.create,
  updateThesisArgument: mocks.update,
  deleteThesisArgument: mocks.remove,
}));
import ThesisArgumentChecks from '@/components/research/ThesisArgumentChecks';

const bull: ThesisArgument = {
  id: 1, side: 'bull', argument: 'El margen operativo sigue subiendo', test_metric: 'Margen operativo > 20%',
  status: 'holding', source_url: 'https://www.sec.gov/x', source_date: '2026-11-01',
  what_to_watch: 'Resultados T4', next_check_date: '2026-12-01', review: 'vencida',
};
const bear: ThesisArgument = {
  id: 2, side: 'bear', argument: 'Deuda alta', test_metric: null, status: 'no_evaluable',
  source_url: null, source_date: null, what_to_watch: null, next_check_date: '2027-03-01', review: 'al_dia',
};
const open = () => fireEvent.click(screen.getByText('Añadir argumento'));
const submit = () => fireEvent.submit(screen.getByRole('button', { name: 'Guardar argumento' }).closest('form')!);
beforeEach(() => vi.clearAllMocks());

describe('lib/research/thesis-arguments', () => {
  it('safeHttpsUrl solo deja pasar https con host', () => {
    expect(safeHttpsUrl('https://a.com/x')).toBe('https://a.com/x');
    for (const bad of ['http://a.com', 'javascript:alert(1)', 'nope', 5, null, 'https://']) expect(safeHttpsUrl(bad)).toBeNull();
  });
  it('coerceArguments descarta filas mal formadas y normaliza el resto', () => {
    expect(coerceArguments('x')).toEqual([]);
    const out = coerceArguments([
      null, { id: 'a', side: 'bull', argument: 'x' }, { id: 1, side: 'mid', argument: 'x' }, { id: 1, side: 'bull', argument: '  ' },
      { id: 3, side: 'bear', argument: 'ok', status: 'raro', source_url: 'http://x.com', review: 'rara', test_metric: ' ' },
      { id: 4, side: 'bull', argument: 'ok', status: 'faded', review: 'al_dia' },
      { id: 5, side: 'bull', argument: 'ok', review: 'vencida' },
    ]);
    expect(out.map((r) => r.id)).toEqual([3, 4, 5]);
    expect(out[0]).toMatchObject({ status: 'no_evaluable', source_url: null, review: 'sin_fecha', test_metric: null });
    expect(out[1]).toMatchObject({ status: 'faded', review: 'al_dia' });
    expect(out[2].review).toBe('vencida');
  });
  it('toInput recorta y deja null lo vacío', () => {
    expect(toInput({ side: 'bear', argument: ' a ', test_metric: ' ', status: 'holding', source_url: '', source_date: '', what_to_watch: ' w ', next_check_date: '' }))
      .toEqual({ side: 'bear', argument: 'a', test_metric: null, status: 'holding', source_url: null, source_date: null, what_to_watch: 'w', next_check_date: null });
  });
});

describe('ThesisArgumentChecks', () => {
  it('lista los argumentos por lado con estado, revisión vencida y fuente https', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bull, bear] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    expect(screen.getByRole('status')).toHaveTextContent('Cargando argumentos');
    expect(await screen.findByText('El margen operativo sigue subiendo')).toBeVisible();
    expect(screen.getByText('Revisión vencida (2026-12-01)')).toBeVisible();
    expect(screen.getByText('Próxima revisión: 2027-03-01')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Fuente' })).toHaveAttribute('href', 'https://www.sec.gov/x');
    expect(screen.getByRole('link', { name: 'Fuente' })).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByText('Deuda alta')).toBeVisible();
    expect(screen.getByText(/Margen operativo > 20%/)).toBeVisible();
    expect(screen.getByText(/Resultados T4/)).toBeVisible();
  });
  it('sin fecha de revisión y lados vacíos', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [{ ...bear, next_check_date: null, review: 'sin_fecha' }] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    expect(await screen.findByText('Sin fecha de revisión')).toBeVisible();
    expect(screen.getByText('Ninguno todavía.')).toBeVisible();
  });
  it('muestra el error de carga, tanto devuelto como lanzado', async () => {
    mocks.list.mockResolvedValue({ ok: false, error: 'Backend caído' });
    const { unmount } = render(<ThesisArgumentChecks ticker="TEST" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Backend caído');
    unmount();
    mocks.list.mockRejectedValue(new Error('x'));
    render(<ThesisArgumentChecks ticker="TEST" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudieron cargar los argumentos.');
  });
  it('no actualiza el estado si se desmonta antes de cargar', async () => {
    let resolve!: (v: unknown) => void;
    mocks.list.mockReturnValue(new Promise((r) => { resolve = r; }));
    const { unmount } = render(<ThesisArgumentChecks ticker="TEST" />);
    unmount();
    resolve({ ok: true, items: [bull] });
    await Promise.resolve();
    mocks.list.mockReturnValue(new Promise((_, r) => { resolve = r; }));
    const second = render(<ThesisArgumentChecks ticker="TEST" />);
    second.unmount();
    resolve(new Error('x'));
    await Promise.resolve();
  });
  it('valida el argumento antes de llamar a la acción', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findAllByText('Ninguno todavía.');
    open(); submit();
    expect(screen.getByRole('alert')).toHaveTextContent('Escribe el argumento.');
    expect(mocks.create).not.toHaveBeenCalled();
  });
  it('crea un argumento, limpia el formulario y pinta la lista devuelta', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [] });
    mocks.create.mockResolvedValue({ ok: true, items: [bear] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findAllByText('Ninguno todavía.');
    open();
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'bear' } });
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: '  Deuda alta ' } });
    fireEvent.change(screen.getByLabelText('Fuente (https)'), { target: { value: 'https://x.com' } });
    submit();
    expect(await screen.findByText('Argumento guardado.')).toBeVisible();
    expect(mocks.create).toHaveBeenCalledWith('TEST', expect.objectContaining({ side: 'bear', argument: 'Deuda alta', source_url: 'https://x.com', status: 'no_evaluable', test_metric: null }));
    expect(screen.getByLabelText('Argumento')).toHaveValue('');
    expect(screen.getByText('Deuda alta')).toBeVisible();
  });
  it('un segundo envío mientras se guarda no duplica la llamada', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [] });
    let finish!: (v: unknown) => void;
    mocks.create.mockReturnValue(new Promise((r) => { finish = r; }));
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findAllByText('Ninguno todavía.');
    open();
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: 'x' } });
    const form = screen.getByRole('button', { name: 'Guardar argumento' }).closest('form')!;
    fireEvent.submit(form); fireEvent.submit(form);
    expect(mocks.create).toHaveBeenCalledTimes(1);
    finish({ ok: true, items: [] });
    await screen.findByText('Argumento guardado.');
  });
  it('conserva el formulario y muestra el 422 si el backend rechaza', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [] });
    mocks.create.mockResolvedValue({ ok: false, error: 'La fuente debe ser https' });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findAllByText('Ninguno todavía.');
    open();
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: 'x' } });
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('La fuente debe ser https');
    expect(screen.getByLabelText('Argumento')).toHaveValue('x');
  });
  it('un fallo de red no deja el botón bloqueado', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [] });
    mocks.create.mockRejectedValue(new Error('net'));
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findAllByText('Ninguno todavía.');
    open();
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: 'x' } });
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo guardar el cambio');
    expect(screen.getByRole('button', { name: 'Guardar argumento' })).toBeEnabled();
  });
  it('cambiar el estado reenvía el argumento completo con el nuevo estado', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bull] });
    mocks.update.mockResolvedValue({ ok: true, items: [{ ...bull, status: 'weakening' }] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findByText(bull.argument);
    fireEvent.change(screen.getAllByLabelText('Estado')[0], { target: { value: 'weakening' } });
    expect(await screen.findByText('Estado actualizado.')).toBeVisible();
    expect(mocks.update).toHaveBeenCalledWith('TEST', 1, {
      side: 'bull', argument: bull.argument, test_metric: bull.test_metric, status: 'weakening', source_url: bull.source_url,
      source_date: bull.source_date, what_to_watch: bull.what_to_watch, next_check_date: bull.next_check_date,
    });
  });
  it('el select de estado muestra el valor que devuelve el servidor, no uno fijo', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bear, { ...bull, status: 'holding' }] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findByText(bull.argument);
    const [forSelect, againstSelect] = screen.getAllByLabelText('Estado').slice(0, 2) as HTMLSelectElement[];
    expect(forSelect).toHaveValue('holding');
    expect(againstSelect).toHaveValue('no_evaluable');
  });
  it('avisa si el servidor degrada a no evaluable el estado pedido al cambiarlo', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [{ ...bull, status: 'weakening' }] });
    mocks.update.mockResolvedValue({ ok: true, items: [{ ...bull, status: 'no_evaluable' }] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findByText(bull.argument);
    fireEvent.change(screen.getAllByLabelText('Estado')[0], { target: { value: 'holding' } });
    expect(await screen.findByText(/Guardado, pero como no evaluable/)).toBeVisible();
    expect(screen.queryByText('Estado actualizado.')).toBeNull();
    expect(screen.getAllByLabelText('Estado')[0]).toHaveValue('no_evaluable');
  });
  it('avisa si el servidor degrada el estado al crear, y no avisa si lo respeta', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bear] });
    mocks.create.mockResolvedValueOnce({ ok: true, items: [bear, { ...bull, id: 9, status: 'no_evaluable' }] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findByText(bear.argument);
    open();
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: 'nuevo' } });
    fireEvent.change(screen.getAllByLabelText('Estado').at(-1)!, { target: { value: 'holding' } });
    submit();
    expect(await screen.findByText(/Guardado, pero como no evaluable/)).toBeVisible();
    mocks.create.mockResolvedValueOnce({ ok: true, items: [bear, { ...bull, id: 9 }, { ...bull, id: 10, status: 'holding' }] });
    fireEvent.change(screen.getByLabelText('Argumento'), { target: { value: 'otro' } });
    fireEvent.change(screen.getAllByLabelText('Estado').at(-1)!, { target: { value: 'holding' } });
    submit();
    expect(await screen.findByText('Argumento guardado.')).toBeVisible();
  });
  it('degradación en inglés', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bull] });
    mocks.update.mockResolvedValue({ ok: true, items: [{ ...bull, status: 'no_evaluable' }] });
    render(<LocaleProvider locale="en"><ThesisArgumentChecks ticker="TEST" /></LocaleProvider>);
    await screen.findByText(bull.argument);
    fireEvent.change(screen.getAllByLabelText('Status')[0], { target: { value: 'weakening' } });
    expect(await screen.findByText(/Saved, but as not evaluable/)).toBeVisible();
  });
  it('quitar llama a delete y refleja la lista nueva; el botón tiene altura táctil', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bull] });
    mocks.remove.mockResolvedValue({ ok: true, items: [] });
    render(<ThesisArgumentChecks ticker="TEST" />);
    await screen.findByText(bull.argument);
    const btn = screen.getByRole('button', { name: /Quitar argumento/ });
    expect(btn).toHaveClass('min-h-[44px]');
    fireEvent.click(btn);
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith('TEST', 1));
    expect(await screen.findByText('Argumento quitado.')).toBeVisible();
    expect(screen.queryByText(bull.argument)).toBeNull();
  });
  it('en inglés', async () => {
    mocks.list.mockResolvedValue({ ok: true, items: [bull] });
    render(<LocaleProvider locale="en"><ThesisArgumentChecks ticker="TEST" /></LocaleProvider>);
    expect(await screen.findByText('Arguments to watch')).toBeVisible();
    expect(screen.getByText('Review overdue (2026-12-01)')).toBeVisible();
    expect(screen.getAllByRole('option', { name: 'Weakening' })[0]).toBeInTheDocument();
  });
});
