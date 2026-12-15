import {act,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
import type {TrackRecordPick,TrackRecordResponse} from '@/lib/actions/propicks-track-record.actions';
const mocks=vi.hoisted(()=>({load:vi.fn()}));
vi.mock('@/lib/actions/propicks-track-record.actions',()=>({getTrackRecord:mocks.load}));
import TrackRecordView from '@/components/proPicks/TrackRecordView';
const pick=(over:Partial<TrackRecordPick>={}):TrackRecordPick=>({ticker:'TEST',name:'Synthetic',currency:'EUR',entry_month:'2026-01',entry_price:100,entry_price_date:'2026-01-02',status:'activo',exit_month:null,exit_price:null,exit_price_date:null,exit_pct:null,spy_pct_exit:null,current_price:110,current_price_date:'2026-10-27',current_stale:false,pct_since_entry:0.1,pct_since_entry_usd:0.1,spy_pct_since_entry:0.02,horizon_date:'2026-04-02',pct_90d:null,spy_pct_90d:null,...over});
const data=(picks:TrackRecordPick[]=[],over:Partial<TrackRecordResponse>={}):TrackRecordResponse=>({snapshots_count:1,history_label:'Histórico corto',months:['2026-01'],stale_threshold_days:7,horizon_days:90,spy:{available:true,source:'local-fixture',latest_date:'2026-10-27'},picks,...over});
beforeEach(()=>vi.clearAllMocks());
describe('ProPicks track record display',()=>{
 it('blocks refresh during load then shows honest empty state',async()=>{
  let resolve!:(v:unknown)=>void;mocks.load.mockReturnValue(new Promise(r=>resolve=r));render(<TrackRecordView/>);
  await waitFor(()=>expect(mocks.load).toHaveBeenCalledOnce());expect(screen.getByRole('button',{name:'Actualizar'})).toBeDisabled();
  await act(async()=>resolve(data([],{snapshots_count:0})));
  expect(await screen.findByText('Aún no hay histórico')).toBeVisible();expect(screen.queryByRole('table')).not.toBeInTheDocument();expect(screen.getByRole('button',{name:'Actualizar'})).toBeEnabled();
 });
 it('shows action error and recovers on explicit refresh',async()=>{
  mocks.load.mockResolvedValueOnce({error:'No se pudo cargar el histórico de selecciones.'}).mockResolvedValueOnce(data([],{snapshots_count:0}));render(<TrackRecordView/>);
  expect((await screen.findByText('No se pudo cargar el histórico de selecciones.')).getAttribute('role')).toBe('alert');fireEvent.click(screen.getByRole('button',{name:'Actualizar'}));
  expect(await screen.findByText('Aún no hay histórico')).toBeVisible();expect(screen.queryByText('No se pudo cargar el histórico de selecciones.')).not.toBeInTheDocument();
 });
 it('A22: al desplegar el histórico, la región enfocable identifica la tabla y avisa si faltan columnas',async()=>{
  mocks.load.mockResolvedValueOnce(data([pick()]));
  render(<TrackRecordView/>);
  const toggle=await screen.findByText(/Ver tabla completa/);
  expect(toggle.closest('details')).not.toHaveAttribute('open');
  fireEvent.click(toggle);
  const region=screen.getByRole('region',{name:/Track record de selecciones ProPicks/});
  expect(region).toBeVisible();
  expect(region).toHaveAttribute('tabindex','0');
  expect(region).toHaveClass('scroll-affordance-x','overflow-x-auto');
  const table=within(region).getByRole('table',{name:/Track record de selecciones ProPicks/});
  expect(table).toHaveAccessibleName(region.getAttribute('aria-label') ?? '');
  region.focus();
  expect(region).toHaveFocus();
  Object.defineProperties(region,{scrollWidth:{value:640},clientWidth:{value:320}});
  fireEvent.scroll(region);
  expect(region).toHaveAccessibleDescription(/Desliza para ver más columnas/);
  region.scrollLeft=320;
  fireEvent.scroll(region);
  expect(region).not.toHaveAttribute('aria-describedby');
 });
 it('shows active, exited and stale records with same-window SPY and missing values',async()=>{
  mocks.load.mockResolvedValue(data([
   pick(),
   pick({ticker:'EXIT',status:'salio',exit_month:'2026-05',exit_price:80,exit_price_date:'2026-05-02',exit_pct:-0.2,exit_pct_usd:-0.2,spy_pct_exit:0,pct_90d:0.03}),
   pick({ticker:'STALE',current_stale:true,current_price_date:'2026-02-03',pct_since_entry:null,spy_pct_since_entry:null,entry_price:null}),
  ]));render(<TrackRecordView/>);
  // La tabla vive colapsada por defecto (#7971): abrirla antes de afirmar visibilidad.
  fireEvent.click(await screen.findByText(/Ver tabla completa/));
  const table=screen.getByRole('table',{name:/Track record de selecciones ProPicks/});
  const row=within(table).getByRole('row',{name:/^TEST/});expect(row).toHaveTextContent('activo');expect(row).toHaveTextContent('+10,0 %');expect(row).toHaveTextContent('SPY +2,0 %');expect(row).toHaveTextContent('pendiente');
  expect(within(table).getByRole('row',{name:/^EXIT/})).toHaveTextContent('-20,0 %');expect(within(table).getByRole('row',{name:/^STALE/})).toHaveTextContent('sin dato actual');
  expect(screen.getByText(/SPY \(local-fixture\)/)).toBeVisible();expect(screen.getByText(/Histórico corto/)).toBeVisible();
 });
 it('does not invent exit/current prices or SPY when unavailable',async()=>{
  mocks.load.mockResolvedValue(data([
   pick({ticker:'EXIT',status:'salio',currency:null,entry_price:null,exit_price:null,exit_pct:null,horizon_date:null}),
   pick({ticker:'ZERO',current_price:null,pct_since_entry:0,pct_since_entry_usd:0,horizon_date:null}),
  ],{spy:{available:false,source:'',latest_date:null}}));render(<TrackRecordView/>);
  // La tabla vive colapsada por defecto (#7971): abrirla antes de afirmar visibilidad.
  fireEvent.click(await screen.findByText(/Ver tabla completa/));
  expect(await screen.findByText('sin precio de salida')).toBeVisible();expect(screen.getByText(/Serie de SPY sin datos todavía/)).toBeVisible();
  expect(screen.queryByText(/pendiente \(/)).not.toBeInTheDocument();expect(within(screen.getByRole('row',{name:/^ZERO/})).getByText('0,0 %')).toBeVisible();
 });
 it('divisa no declarada: importes N/D y motivo una sola vez, sin número pelado ni símbolo vacío; con divisa válida se formatea',async()=>{
  mocks.load.mockResolvedValue(data([
   pick({ticker:'SINDIV',currency:null,entry_price:93.9,current_price:95.1,horizon_date:null}),
   pick({ticker:'CONDIV',currency:'USD',entry_price:93.9,current_price:95.1,horizon_date:null}),
  ]));const {container}=render(<TrackRecordView/>);
  const sin=within(await screen.findByRole('row',{name:/^SINDIV/}));
  expect(sin.getAllByText(/N\/D/).length).toBe(2);expect(screen.getAllByText(/Precios en N\/D: la selección congelada no declara divisa/)).toHaveLength(1);expect(container.textContent).not.toMatch(/NaN|undefined|null/);
  expect(screen.getByRole('row',{name:/^SINDIV/})).not.toHaveTextContent('93.9');
  expect(screen.getByRole('row',{name:/^CONDIV/})).toHaveTextContent(/93,90/);expect(screen.getByRole('row',{name:/^CONDIV/})).not.toHaveTextContent('divisa no declarada');
 });
 it('shows the fixed measurement notices only when there is history, and tolerates an old backend without them',async()=>{
  const avisos=['Solo hacia delante: aviso A.','Histórico retroactivo: NO_MEDIDO (no PIT).'];
  mocks.load.mockResolvedValueOnce(data([pick()],{avisos_pit:avisos}));const {unmount}=render(<TrackRecordView/>);
  const lista=await screen.findByRole('list',{name:'Límites de medición'});expect(within(lista).getAllByRole('listitem')).toHaveLength(2);
  expect(within(lista).getByText(/NO_MEDIDO \(no PIT\)/)).toBeVisible();unmount();
  mocks.load.mockResolvedValueOnce(data([pick()]));render(<TrackRecordView/>);
  await screen.findByRole('table');expect(screen.queryByRole('list',{name:'Límites de medición'})).not.toBeInTheDocument();
 });
 it('hides the notices on an empty history',async()=>{
  mocks.load.mockResolvedValue(data([],{snapshots_count:0,avisos_pit:['Aviso.']}));render(<TrackRecordView/>);
  await screen.findByText('Aún no hay histórico');expect(screen.queryByRole('list',{name:'Límites de medición'})).not.toBeInTheDocument();
 });
 it.each(['respuesta','rechazo','timeout'])('retira el histórico anterior si falla Actualizar (%s) y permite reintentar',async(failure)=>{
  mocks.load.mockReset().mockResolvedValueOnce(data([pick({ticker:'ANTERIOR'})],{avisos_pit:['Aviso A.']}));
  const late=failure==='timeout'?Promise.withResolvers<TrackRecordResponse>():null;
  if(late) mocks.load.mockReturnValueOnce(late.promise);
  else if(failure==='rechazo') mocks.load.mockRejectedValueOnce(new Error('offline'));
  else mocks.load.mockResolvedValueOnce({error:'No se pudo cargar el histórico de selecciones.'});

  render(<TrackRecordView/>);
  fireEvent.click(await screen.findByText(/Ver tabla completa/));
  expect(screen.getByText('ANTERIOR')).toBeVisible();
  expect(screen.getByRole('list',{name:'Límites de medición'})).toBeVisible();
  expect(screen.getByText(/toda la columna está pendiente/)).toBeVisible();
  const refresh=screen.getByRole('button',{name:'Actualizar'});
  if(late) vi.useFakeTimers();
  try {
   fireEvent.click(refresh);
   if(late) await act(async()=>{await vi.advanceTimersByTimeAsync(35_000);});
  } finally {
   if(late) vi.useRealTimers();
  }
  expect(await screen.findByRole('alert')).toHaveTextContent(failure==='timeout'?/35 segundos/:/No se pudo cargar el histórico/);
  expect(screen.queryByRole('list',{name:'Límites de medición'})).not.toBeInTheDocument();
  expect(screen.queryByText('ANTERIOR')).not.toBeInTheDocument();
  expect(screen.queryByText(/Histórico corto/)).not.toBeInTheDocument();
  expect(screen.queryByText(/toda la columna está pendiente/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Ver tabla completa/)).not.toBeInTheDocument();

  expect(refresh).toBeEnabled();
  mocks.load.mockResolvedValueOnce(data([],{snapshots_count:0}));
  fireEvent.click(refresh);
  expect(screen.queryByText('ANTERIOR')).not.toBeInTheDocument();
  expect(await screen.findByText('Aún no hay histórico')).toBeVisible();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  if(late){
   await act(async()=>late.resolve(data([pick({ticker:'TARDIO'})])));
   expect(screen.queryByText('TARDIO')).not.toBeInTheDocument();
   expect(screen.getByText('Aún no hay histórico')).toBeVisible();
  }
 });

 it('sin retorno USD no empareja el retorno local con SPY',async()=>{
  mocks.load.mockResolvedValue(data([pick({ticker:'EURX',pct_since_entry:0.5,pct_since_entry_usd:null,spy_pct_since_entry:0.02})]));
  render(<TrackRecordView/>);
  fireEvent.click(await screen.findByText(/Ver tabla completa/));
  const row=within(await screen.findByRole('table')).getByRole('row',{name:/^EURX/});
  expect(row).toHaveTextContent('+50,0 %');
  expect(row).toHaveTextContent(/sin FX fechado, no comparable/);
  expect(row).not.toHaveTextContent('SPY +2,0 %');
 });
 it('panel de pruebas: sin FX aplicado no publica bate a SPY; con FX, mediana USD y sin-FX aparte',async()=>{
  const summary={currency:'USD',picks_total:5,picks_matured_90d:5,picks_measured_90d:4,picks_missing_outcome_90d:0,picks_missing_fx_90d:1,picks_stale_entry_90d:0,cohorts_matured_90d:1,cohorts_measured_90d:1,min_cohorts_for_claim:12,evidence_status:'insufficient_sample' as const,distinct_tickers_measured_90d:4,median_pct_90d:0.1125,mean_pct_90d:0.09375,median_spy_pct_90d:0.1,median_excess_vs_spy_90d:0.0125,share_beating_spy_90d:0.5,share_negative_90d:0.25,median_pct_90d_net_est:0.11,median_excess_vs_spy_90d_net_est:0.01};
  mocks.load.mockResolvedValueOnce(data([pick()],{summary_90d:summary,benchmark:{symbol:'SPY',currency:'USD',fx_applied:false}}));
  const {unmount}=render(<TrackRecordView/>);
  expect(await screen.findByText(/no se publica comparación con SPY/)).toBeVisible();
  expect(screen.queryByText(/bate a SPY/)).not.toBeInTheDocument();unmount();
  mocks.load.mockResolvedValueOnce(data([pick()],{summary_90d:summary,benchmark:{symbol:'SPY',currency:'USD',fx_applied:true,comparison_currency:'USD'},cost_model:{version:'costs-v1-assumed',basis:'supuesto',round_trip_bps_usd:30,round_trip_bps_non_usd_incl_fx:80,round_trip_bps_benchmark:5}}));
  render(<TrackRecordView/>);
  expect(await screen.findByText(/Muestra corta: 1 de 12 cohortes/)).toBeVisible();
  expect(screen.getByText(/Mediana a 90 días en USD \(n=4, 0 sin resultado, 1 sin FX fechado y 0 con precio de entrada/)).toBeVisible();
  expect(screen.getByText(/30 bps ida y vuelta en USD, 80 bps fuera de USD/)).toBeVisible();
  const help=/Más información: Pruebas visibles/;
  fireEvent.click(screen.getByRole('button',{name:help}));
  const dialog=await screen.findByRole('dialog',{name:help});
  expect(within(dialog).getByText(/Comparación en USD: cada retorno se convierte con el FX fechado/)).toBeVisible();
 });

 it('extremos r62: carga visible, duplicados una vez y resumen incoherente sin cifras',async()=>{
  let resolve!:(v:unknown)=>void;mocks.load.mockReturnValueOnce(new Promise(r=>resolve=r));
  const {unmount}=render(<TrackRecordView/>);
  expect(await screen.findByRole('status')).toHaveTextContent(/Cargando el histórico/);
  const summary={currency:'USD',picks_total:2,picks_matured_90d:2,picks_measured_90d:5,picks_missing_outcome_90d:0,distinct_tickers_measured_90d:5,median_pct_90d:0.1,median_spy_pct_90d:0.02,median_excess_vs_spy_90d:0.08,share_beating_spy_90d:2,share_negative_90d:0,median_pct_90d_net_est:null,median_excess_vs_spy_90d_net_est:null};
  await act(async()=>resolve(data([pick(),pick({ticker:'test'}),pick({ticker:'OTRO'})],{summary_90d:summary,benchmark:{symbol:'SPY',currency:'USD',fx_applied:true},avisos_pit:['Aviso.','Aviso.']})));
  expect(await screen.findByText(/Ver tabla completa \(2 filas\)/)).toBeVisible();
  expect(screen.getByText(/resumen recibido no cuadra/)).toBeVisible();
  expect(screen.queryByText(/Mediana a 90 días/)).not.toBeInTheDocument();
  expect(within(screen.getByRole('list',{name:'Límites de medición'})).getAllByRole('listitem')).toHaveLength(1);
  unmount();
 });

 it('extremos r63: denominadores que no suman, cohortes duplicadas/imposibles y avisos repetidos',async()=>{
  const summary={currency:'USD',picks_total:9,picks_matured_90d:5,picks_measured_90d:4,picks_missing_outcome_90d:0,picks_missing_fx_90d:0,picks_stale_entry_90d:0,cohorts_matured_90d:1,cohorts_measured_90d:1,min_cohorts_for_claim:12,evidence_status:'insufficient_sample' as const,distinct_tickers_measured_90d:4,median_pct_90d:0.1,mean_pct_90d:0.1,median_spy_pct_90d:0.02,median_excess_vs_spy_90d:0.08,share_beating_spy_90d:0.5,share_negative_90d:0.25,median_pct_90d_net_est:0.09,median_excess_vs_spy_90d_net_est:0.07};
  const cohort={month:'2026-01',as_of:'2026-01-01',funnel_version:'v1',universe_size:100,passed_count:20,picks_with_entry_price:20,entry_price_stale_gt_7d:2,non_usd_picks:5};
  mocks.load.mockResolvedValue(data([
   pick({pct_90d:Number.NaN,horizon_date:'2027-02-01',pct_since_entry:-2,pct_since_entry_usd:-2}),
   pick({ticker:'OTRO',pct_90d:null,horizon_date:'2027-01-15'}),
  ],{summary_90d:summary,benchmark:{symbol:'SPY',currency:'USD',fx_applied:true},
     cohorts:[cohort,cohort,{...cohort,month:'2026-02',passed_count:200},{...cohort,month:'2026-03',non_usd_picks:99}],
     avisos_pit:[' Aviso  A. ','aviso a.','']}));
  const {unmount}=render(<TrackRecordView/>);
  // 4 medidos + 0 + 0 + 0 no son los 5 maduros: resumen incoherente.
  expect(await screen.findByText(/resumen recibido no cuadra/)).toBeVisible();
  expect(screen.queryByText(/Mediana a 90 días/)).not.toBeInTheDocument();
  // Tabla (2 únicas) frente a total registrado (9): conteo reconciliado.
  expect(screen.getByTestId('track-record-counts')).toHaveTextContent(/2 selecciones únicas de 9 registradas/);
  // NaN también es pendiente y manda la fecha más temprana válida.
  expect(screen.getByText(/toda la columna está pendiente hasta el 15 ene/)).toBeVisible();
  expect(within(screen.getByRole('list',{name:'Límites de medición'})).getAllByRole('listitem')).toHaveLength(1);
  fireEvent.click(screen.getByText(/Ver tabla completa/));
  const row=within(screen.getByRole('table')).getByRole('row',{name:/^TEST/});
  expect(row).not.toHaveTextContent('-200');
  unmount();
  // Con denominadores que suman, solo la cohorte válida y una vez.
  mocks.load.mockResolvedValue(data([pick()],{summary_90d:{...summary,picks_missing_fx_90d:1},
   benchmark:{symbol:'SPY',currency:'USD',fx_applied:true},
   cohorts:[cohort,cohort,{...cohort,month:'2026-02',passed_count:200},{...cohort,month:'2026-03',non_usd_picks:99}]}));
  render(<TrackRecordView/>);
  expect(await screen.findByText(/2026-01: 20 pasaron de 100/)).toBeVisible();
  expect(screen.getAllByText(/pasaron de/)).toHaveLength(1);
 });

 it('fecha de cálculo: medianoche se resuelve en Madrid, no en la zona del navegador', async()=>{
  mocks.load.mockResolvedValue(data([pick()],{generated_at:'2026-12-15T23:30:00Z'}));
  render(<TrackRecordView/>);
  expect(await screen.findByTestId('track-record-generated-at')).toHaveTextContent(/Calculado el 16 dic 2026[^;]*00:30/u);
 });

 it('855 filas: pinta una página, N/D sin duplicar y fecha de cálculo visible',async()=>{
  const picks=Array.from({length:855},(_,i)=>pick({ticker:`T${i}`,currency:null,entry_price:10,current_price:11,pct_since_entry:null,pct_since_entry_usd:null,spy_pct_since_entry:null,horizon_date:null}));
  mocks.load.mockResolvedValue(data(picks,{generated_at:'2026-12-15T10:00:00+00:00'}));
  render(<TrackRecordView/>);
  expect(await screen.findByText(/Ver tabla completa \(855 filas\)/)).toBeVisible();
  expect(screen.getByTestId('track-record-generated-at')).toHaveTextContent(/Calculado el/);
  fireEvent.click(screen.getByText(/Ver tabla completa/));
  const table=screen.getByRole('table');
  expect(within(table).getAllByRole('row')).toHaveLength(51);
  expect(screen.queryByText('T854')).not.toBeInTheDocument();
  expect(table.textContent).not.toContain('SPY —');
  expect(screen.getAllByText(/Precios en N\/D en 855 filas/)).toHaveLength(1);
  expect(screen.getByTestId('track-record-page-info')).toHaveTextContent(/Página 1 de 18/);
  fireEvent.click(screen.getByRole('button',{name:'Siguiente'}));
  expect(within(table).getAllByRole('row')).toHaveLength(51);
  expect(screen.getByText('T50')).toBeVisible();
  expect(screen.queryByText('T0')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Buscar en el histórico'),{target:{value:'T854'}});
  expect(screen.getByText('T854')).toBeVisible();
  expect(screen.getByTestId('track-record-page-info')).toHaveTextContent(/de 1 con la búsqueda \(855 en total\)/);
 });
 it('conteos que cuadran y sin historial vencido con primer vencimiento',async()=>{
  mocks.load.mockResolvedValue(data([pick(),pick({ticker:'OTRA',company_id:2})],{
   counts:{registered_picks:780,without_ticker:3,duplicates_collapsed:10,table_rows:767,passed_count_total:780,currency_undeclared_rows:0},
   summary_90d:{picks_total:767,picks_matured_90d:0,picks_measured_90d:0,picks_missing_outcome_90d:0,distinct_tickers_measured_90d:0,median_pct_90d:null,median_spy_pct_90d:null,median_excess_vs_spy_90d:null,share_beating_spy_90d:null,share_negative_90d:null,median_pct_90d_net_est:null,median_excess_vs_spy_90d_net_est:null,first_horizon_date:'2026-12-24'},
   benchmark:{symbol:'SPY',currency:'USD',fx_applied:true}}));
  render(<TrackRecordView/>);
  expect(await screen.findByTestId('track-record-counts')).toHaveTextContent(/780 selecciones registradas = 767 en la tabla \+ 10 duplicadas/);
  expect(screen.getByTestId('track-record-no-matured')).toHaveTextContent(/Sin historial vencido todavía: 0 de 767/);
  expect(screen.getByTestId('track-record-no-matured')).toHaveTextContent(/24 dic/);
 });
});
