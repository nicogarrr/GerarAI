import {act,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
const mocks=vi.hoisted(()=>({save:vi.fn(),success:vi.fn(),error:vi.fn()}));
vi.mock('@/lib/actions/portfolio-settings.actions',()=>({savePortfolioBaseCurrency:mocks.save}));
vi.mock('sonner',()=>({toast:{success:mocks.success}}));
vi.mock('@/lib/toast',()=>({showErrorToast:mocks.error}));
import BaseCurrencyForm from '@/components/settings/BaseCurrencyForm';
async function selectUsd(){fireEvent.keyDown(screen.getByRole('combobox',{name:'Divisa base'}),{key:'ArrowDown'});fireEvent.click(await screen.findByRole('option',{name:'USD · Dólar estadounidense'}));}
beforeEach(()=>vi.clearAllMocks());
describe('base currency save control',()=>{
 it('blocks saving unchanged currency and shows supplied source date',()=>{
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'eur',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);
  const save=screen.getByRole('button',{name:'Guardar'});
  expect(save).toBeDisabled();
  expect(save).toHaveAccessibleDescription('Elige otra divisa para poder guardar.');
  expect(screen.getByText('Elige otra divisa para poder guardar.')).toBeVisible();
  fireEvent.click(save);expect(mocks.save).not.toHaveBeenCalled();
  expect(screen.getByText(/Último tipo de cambio registrado: BCE, del/)).toBeVisible();
 });
 it('shows default currency and honest missing FX date',()=>{
  render(<BaseCurrencyForm initial={{id:null,name:'Main',base_currency:'',is_default:true,tax_currency:'EUR',fx_source:{source:null,latest_rate_date:null,base_currency:'EUR'}}}/>);
  expect(screen.getByRole('combobox')).toHaveTextContent('EUR');expect(screen.getByText(/No se informa de ningún tipo de cambio registrado/)).toBeVisible();
 });
 it.each([{source:'NBG',latest_rate_date:null},{source:null,latest_rate_date:'2026-10-27'}])('does not infer a source or date for partial metadata', fx=>{
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{...fx,base_currency:'EUR'}}}/>);
  expect(screen.getByText(/No se pudo identificar la fuente y la fecha/)).toBeVisible();
  expect(screen.getByText(/No se pudo identificar la fuente y la fecha/)).not.toHaveTextContent(/BCE|NBG/);
 });
 it('retains a saved currency outside the menu catalog',async()=>{
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'AUD',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'AUD'}}}/>);expect(screen.getByRole('combobox')).toHaveTextContent('AUD');
  fireEvent.keyDown(screen.getByRole('combobox'),{key:'ArrowDown'});expect(await screen.findByRole('option',{name:'AUD'})).toBeVisible();
 });
 it('sends selected currency, blocks save while pending and marks confirmed value saved',async()=>{
  let resolve!:(v:unknown)=>void;mocks.save.mockReturnValue(new Promise(r=>resolve=r));
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();
  expect(screen.getByRole('combobox',{name:'Divisa base'})).toHaveTextContent('USD · Dólar estadounidense');
  expect(screen.getByRole('button',{name:'Guardar'})).toBeEnabled();
  expect(screen.queryByText('Elige otra divisa para poder guardar.')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Guardar'}));expect(mocks.save).toHaveBeenCalledWith('USD');
  expect(screen.getByRole('button',{name:'Guardando…'})).toBeDisabled();
  await act(async()=>resolve({id:1,name:'Main',base_currency:'USD',is_default:true}));
  expect(mocks.success).toHaveBeenCalledWith('Divisa base: USD. Cartera revalorada.');
  expect(screen.getByRole('button',{name:'Guardar'})).toHaveAccessibleDescription('Elige otra divisa para poder guardar.');expect(mocks.error).not.toHaveBeenCalled();
 });
 it('failed save retains unsaved selection, exposes error and permits retry',async()=>{
  mocks.save.mockRejectedValueOnce(new Error('Fallo')).mockResolvedValueOnce({id:1,name:'Main',base_currency:'USD',is_default:true});
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  const alert=await screen.findByRole('alert');expect(alert).toHaveTextContent('Fallo');expect(mocks.error).not.toHaveBeenCalled();
  expect(alert).toHaveAttribute('tabindex','-1');expect(document.activeElement).toBe(alert);
  expect(screen.getByRole('combobox')).toHaveTextContent('USD');expect(screen.getByRole('button',{name:'Guardar'})).toBeEnabled();expect(mocks.success).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Guardar'}));await waitFor(()=>expect(mocks.success).toHaveBeenCalledOnce());
  expect(mocks.save).toHaveBeenCalledTimes(2);expect(screen.getByRole('button',{name:'Guardar'})).toBeDisabled();expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 });
 it.each([['Failed to fetch'],['Failed to find Server Action']])('actionable failure (%s): alert plus one toast with retry',async message=>{
  mocks.save.mockRejectedValueOnce(new Error(message)).mockResolvedValueOnce({id:1,name:'Main',base_currency:'USD',is_default:true});
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  await screen.findByRole('alert');await waitFor(()=>expect(mocks.error).toHaveBeenCalledTimes(1));
  const retry=mocks.error.mock.calls[0][1].onRetry as()=>void;await retry();
  await waitFor(()=>expect(mocks.success).toHaveBeenCalledOnce());expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 });
 it('duplicate exception (informative cause): alert plus one toast',async()=>{
  mocks.save.mockRejectedValue(new Error('Alert already exists'));
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  await screen.findByRole('alert');await waitFor(()=>expect(mocks.error).toHaveBeenCalledTimes(1));
 });
 it('retry saves the current currency, not the one from the failed render',async()=>{
  mocks.save.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({id:1,name:'Main',base_currency:'GBP',is_default:true});
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  await screen.findByRole('alert');await waitFor(()=>expect(mocks.error).toHaveBeenCalledTimes(1));
  fireEvent.keyDown(screen.getByRole('combobox',{name:'Divisa base'}),{key:'ArrowDown'});fireEvent.click(await screen.findByRole('option',{name:'GBP · Libra esterlina'}));
  const retry=mocks.error.mock.calls[0][1].onRetry as()=>void;await retry();
  await waitFor(()=>expect(mocks.save).toHaveBeenCalledTimes(2));expect(mocks.save).toHaveBeenNthCalledWith(2,'GBP');
 });
 it('retry during a pending save does not double-submit',async()=>{
  let resolveSecond!:(v:unknown)=>void;
  mocks.save.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValueOnce(new Promise(r=>resolveSecond=r));
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  await screen.findByRole('alert');await waitFor(()=>expect(mocks.error).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole('button',{name:'Guardar'}));await waitFor(()=>expect(mocks.save).toHaveBeenCalledTimes(2));
  const retry=mocks.error.mock.calls[0][1].onRetry as()=>void;await retry();
  expect(mocks.save).toHaveBeenCalledTimes(2);
  await act(async()=>resolveSecond({id:1,name:'Main',base_currency:'USD',is_default:true}));
 });
 it('alert clears when the currency changes',async()=>{
  mocks.save.mockRejectedValue(new Error('Fallo'));
  render(<BaseCurrencyForm initial={{id:1,name:'Main',base_currency:'EUR',is_default:true,tax_currency:'EUR',fx_source:{source:'BCE',latest_rate_date:'2026-10-27',base_currency:'EUR'}}}/>);await selectUsd();fireEvent.click(screen.getByRole('button',{name:'Guardar'}));
  await screen.findByRole('alert');
  fireEvent.keyDown(screen.getByRole('combobox',{name:'Divisa base'}),{key:'ArrowDown'});fireEvent.click(await screen.findByRole('option',{name:'GBP · Libra esterlina'}));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 });
});
