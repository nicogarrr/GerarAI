import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('next/link',()=>({default:({children,...props}:React.AnchorHTMLAttributes<HTMLAnchorElement>)=><a {...props}>{children}</a>}));
// NewsEventsFlow usa getT(): sin cookie el locale es «es».
const { preferences } = vi.hoisted(() => ({ preferences: { locale: 'es' as 'es'|'en' } }));
vi.mock('@/lib/i18n/server', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/i18n/server')>();
  const { createTranslator } = await import('@/lib/i18n/translate');
  return { ...actual, getT: async () => createTranslator(preferences.locale), getLocale: async () => preferences.locale };
});
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';

// El flujo pintaba DOS árboles por evento: tarjetas móvil (<ul> md:hidden) y
// tabla escritorio (hidden md:block). Contrato (decisión de diseño,
// 2026-11-14): UNA tabla nativa responsiva (patrón #5653…#5667): un evento =
// una fila, con etiquetas por celda en ancho de tarjeta; caption, scope y la
// región de scroll con teclado se conservan.
const event=(id:number,over:Record<string,unknown>={})=>({
  id,ticker:'ASTS',date:'2026-10-24T19:00:00Z',title:`Titular ${id}`,source:`Fuente ${id}`,url:`https://x.example/${id}`,
  event_type:'earnings',materiality_score:5,impact_direction:'positive',requires_update:true,
  news_lane:'empresa',archive:false,...over,
});
const view=(props:React.ComponentProps<typeof NewsEventsFlow>)=>NewsEventsFlow(props);

describe('NewsEventsFlow responsivo (una fila por evento)',()=>{
 it('un evento = una fila (sin <ul> de tarjetas ni tabla duplicada)',async()=>{
  render(await view({events:[event(1),event(2)], hasMore:false, lane:'empresa', page:1, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.queryByRole('list')).not.toBeInTheDocument();
  const table=screen.getByRole('table');
  // Cabecera + 2 eventos = 3 filas (antes: 3 en la tabla + 2 tarjetas <li>).
  expect(within(table).getAllByRole('row')).toHaveLength(3);
  // Cada titular aparece UNA vez (antes: tarjeta + tabla).
  expect(screen.getAllByText('Titular 1')).toHaveLength(1);
  expect(screen.getAllByText('Fuente 1')).toHaveLength(1);
 });
 it('la fila única conserva etiquetas móviles, badge de revisión y caption',async()=>{
  render(await view({events:[event(1)], hasMore:false, lane:'empresa', page:1, portfolioTickers:['ASTS'], watchlistTickers:[]}));
  const table=screen.getByRole('table');
  const rows=within(table).getAllByRole('row');
  for (const label of ['Ticker','Fecha','Titular','Materialidad','Estado y detalle']) {
    expect(within(rows[1]).getByText(label)).toBeInTheDocument();
  }
  expect(within(rows[1]).getAllByText('Revisar')).toHaveLength(1);
  expect(within(rows[1]).getByRole('link', { name: 'ASTS' })).toHaveAttribute('href', '/research/ASTS');
 });
 it('la única tabla usa el espacio real del panel, sin esconder el contexto en tablet',async()=>{
  render(await view({events:[event(1)], hasMore:false, lane:'empresa', page:1, ticker:'ASTS', inFicha:true, portfolioTickers:[], watchlistTickers:[]}));
  const table=screen.getByRole('table');
  const region=table.closest('[role="region"]');
  expect(region).toHaveAttribute('tabindex','0');
  expect(region).toHaveClass('@container','scroll-affordance-x','overflow-x-auto');
  expect(table).toHaveClass('block','md:@2xl:table','md:@2xl:min-w-[650px]');
  expect(table).not.toHaveClass('md:min-w-[650px]');
  const row=within(table).getAllByRole('row')[1];
  expect(row).toHaveClass('block','md:@2xl:table-row');
  expect(within(row).getByText('Estado y detalle')).toHaveClass('md:@2xl:hidden');
  expect(within(row).getByText('Ver contexto').closest('summary')).toHaveClass('min-h-11');
 });
 it.each([['es','Fecha no verificada'],['en','Date not verified']] as const)('labels absent or unknown date provenance in %s', async (locale, unverified) => {
  preferences.locale = locale;
  try {
   render(await view({events:[event(1,{date_source:'source'}),event(2,{date_source:null}),event(3,{date_source:'unknown_provider'}),event(4,{date_source:'gdelt_first_seen'}),event(5,{date_source:'ingested_at_fallback'})], inFicha:true, ticker:'ASTS', hasMore:false, lane:'empresa', page:1, portfolioTickers:[], watchlistTickers:[]}));
   const row=(id:number)=>within(screen.getByText(`Titular ${id}`).closest('tr')!);
   expect(row(1).getByTestId('news-relative-date')).toBeInTheDocument();
   for (const id of [2,3]) {
    expect(row(id).getByText(unverified)).toBeInTheDocument();
    expect(row(id).queryByTestId('news-relative-date')).not.toBeInTheDocument();
   }
   for (const id of [4,5]) {
    expect(row(id).queryByText(unverified)).not.toBeInTheDocument();
    expect(row(id).queryByTestId('news-relative-date')).not.toBeInTheDocument();
   }
  } finally { preferences.locale = 'es'; }
 });
 it('estado vacío una sola vez (sin div móvil aparte)',async()=>{
  render(await view({events:[], hasMore:false, lane:'empresa', page:1, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.getAllByText('Sin eventos de noticias todavía.')).toHaveLength(1);
 });
});
