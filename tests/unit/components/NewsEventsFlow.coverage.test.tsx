import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
const routing = vi.hoisted(() => ({ pending: false }));
vi.mock('next/link',()=>({default:({children,...props}:React.AnchorHTMLAttributes<HTMLAnchorElement>)=><a {...props}>{children}</a>, useLinkStatus: () => ({ pending: routing.pending })}));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers(),
}));
import { NewsEventsFlow, eventDateText } from '@/components/research/NewsEventsFlow';

// Cobertura de ramas del flujo (puerta >=85% por archivo): paginación ficha vs
// portada, chips de cobertura/gobierno/macro, notas de fecha y estados vacíos.
const event=(id:number,over:Record<string,unknown>={})=>({
  id,ticker:'ASTS',date:'2026-10-24T19:00:00Z',title:`Titular ${id}`,source:`Fuente ${id}`,url:`https://x.example/${id}`,
  event_type:'earnings',materiality_score:5,impact_direction:'positive',requires_update:true,
  news_lane:'empresa',archive:false,...over,
});
const view=(props:React.ComponentProps<typeof NewsEventsFlow>)=>NewsEventsFlow(props);

describe('NewsEventsFlow cobertura de ramas',()=>{
 it('paginación dentro de la ficha apunta a /research/:ticker#noticias',async()=>{
  render(await view({events:[event(1),event(2)], hasMore:true, lane:'empresa', page:2, ticker:'ASTS', portfolioTickers:[], watchlistTickers:[], inFicha:true}));
  const navs=screen.getAllByRole('navigation');
  const prev=within(navs[0]).getByRole('link',{name:/Anterior/});
  expect(prev).toHaveAttribute('href','/research/ASTS?view=fuentes#noticias');
  expect(within(navs[0]).getByRole('link',{name:/Siguiente/})).toHaveAttribute('href','/research/ASTS?view=fuentes&pagina=3#noticias');
  // En la ficha el paginador va sin contador: duplicaba título y
  // paginación antes del primer titular (ruido).
  expect(screen.queryByText(/2 eventos en la página 2/)).not.toBeInTheDocument();
 });
 it('paginación en portada conserva lane y ticker, y los carriles enlazan con ticker',async()=>{
  render(await view({events:[event(1)], hasMore:true, lane:'empresa', page:2, ticker:'ASTS', portfolioTickers:[], watchlistTickers:[]}));
  const navs=screen.getAllByRole('navigation');
  const pager=navs.find((n)=>within(n).queryByRole('link',{name:/Anterior/}));
  expect(pager).toBeTruthy();
  expect(within(pager!).getByRole('link',{name:/Anterior/})).toHaveAttribute('href','/research/news?lane=empresa&ticker=ASTS');
  expect(within(pager!).getByRole('link',{name:/Siguiente/})).toHaveAttribute('href','/research/news?lane=empresa&ticker=ASTS&pagina=3');
  const links=screen.getAllByRole('link').map((a)=>a.getAttribute('href')??'');
  expect(links.some((h)=>h.includes('lane=macro')&&h.includes('ticker=ASTS'))).toBe(true);
 });
 it('muestra el aviso durante la transición y lo retira cuando el router vuelve a reposo',async()=>{
  const layout=await view({events:[event(1)],hasMore:true,lane:'empresa',page:2,ticker:'ASTS',portfolioTickers:[],watchlistTickers:[]});
  const rendered=render(<div data-test-phase="idle">{layout}</div>);
  const next=()=>screen.getAllByRole('link',{name:/Siguiente/}).find((link)=>link.getAttribute('rel')==='next')!;
  expect(within(next()).queryByText(/Cargando/)).toBeNull();
  try {
   routing.pending=true;
   rendered.rerender(<div data-test-phase="pending">{await view({events:[event(1)],hasMore:true,lane:'empresa',page:2,ticker:'ASTS',portfolioTickers:[],watchlistTickers:[]})}</div>);
   expect(within(next()).getByText(/Cargando/)).toBeInTheDocument();
   routing.pending=false;
   rendered.rerender(<div data-test-phase="settled">{await view({events:[event(1)],hasMore:true,lane:'empresa',page:2,ticker:'ASTS',portfolioTickers:[],watchlistTickers:[]})}</div>);
   expect(within(next()).queryByText(/Cargando/)).toBeNull();
   expect(next()).toHaveAttribute('href','/research/news?lane=empresa&ticker=ASTS&pagina=3');
  } finally { routing.pending=false; }
 });
 it('chips de cobertura, gobierno y macro con/sin tema',async()=>{
  render(await view({events:[
   event(1,{coverage_count:3,news_lane:'gobierno',source:'Reuters',coverage:[{source:'Yahoo',url:'https://y.example/1'},{source:'Bloomberg',url:'https://b.example/1'}]}),
   event(2,{news_lane:'macro',macro_theme:'tipos'}),
   event(3,{news_lane:'macro',coverage_count:1}),
  ], hasMore:false, lane:'empresa', page:1, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.getByText(/3 fuentes/)).toBeInTheDocument();
  expect(screen.getByText('Gobierno')).toBeInTheDocument();
  expect(screen.getAllByText(/^Macro/).length).toBeGreaterThan(0);
 });
 it('notas de fecha por origen y contexto con y sin datos',async()=>{
  render(await view({events:[
   event(1,{date_source:'ingested_at_fallback',source_tier:null,impact_direction:null,portfolio_weight:null,source:''}),
   event(2,{date_source:'gdelt_first_seen',source_tier:'alambre',portfolio_weight:0.125,date:'2026-10-24'}),
   event(3,{materiality_score:8,date:'2026-10-24T00:00:00Z'}),
   event(4,{materiality_score:2}),
  ], hasMore:false, lane:'empresa', page:1, portfolioTickers:['ASTS'], watchlistTickers:[]}));
  expect(screen.getAllByText(/fecha de ingesta/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/vía GDELT/).length).toBeGreaterThan(0);
 });
 it('estado vacío para-ti sin cartera y carril macro',async()=>{
  const {container:a}=render(await view({events:[], hasMore:false, lane:'para-ti', page:1, portfolioTickers:[], watchlistTickers:[]}));
  expect(a.firstChild).toBeTruthy();
  const {container:b}=render(await view({events:[], hasMore:false, lane:'macro', page:1, portfolioTickers:['ASTS'], watchlistTickers:[]}));
  expect(b.firstChild).toBeTruthy();
 });
 it('copias del mismo medio o conteo sin lista no son «N fuentes»',async()=>{
  render(await view({events:[
   event(1,{coverage_count:3,source:'Reuters',coverage:[{source:'Reuters',url:'https://r.example/2'},{source:'reuters',url:'https://r.example/3'}]}),
   event(2,{coverage_count:4}),
   event(3,{coverage_count:2,source:'Reuters',coverage:[{source:'Yahoo',url:'https://y.example/3'}]}),
  ], hasMore:false, lane:'empresa', page:1, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.queryByText(/3 fuentes/)).toBeNull();
  expect(screen.queryByText(/4 fuentes/)).toBeNull();
  expect(screen.getByText(/2 fuentes/)).toBeInTheDocument();
 });
 it('materialidad fuera de escala o sin evaluar no pinta cifra; ticker-lista no enlaza; fecha futura no es «ahora»',async()=>{
  const future=new Date(Date.now()+86400000).toISOString();
  const {container}=render(await view({events:[
   event(1,{materiality_score:90}),
   event(2,{materiality_score:0}),
   event(3,{ticker:'AAPL,MSFT',date:future,date_source:'source'}),
  ], hasMore:false, lane:'empresa', page:1, portfolioTickers:['AAPL'], watchlistTickers:[]}));
  expect(container).not.toHaveTextContent('10/10');
  expect(container).not.toHaveTextContent('0/10');
  expect(screen.queryByRole('link',{name:'AAPL,MSFT'})).toBeNull();
  expect(screen.queryByRole('link',{name:'AAPL'})).toBeNull();
  expect(screen.queryByTestId('news-relative-date')).toBeNull();
  expect(container).not.toHaveTextContent('ahora mismo');
 });
 it('eventDateText: día sin hora, medianoche ISO y hora real',()=>{
  const day=eventDateText('2026-10-24','es');
  expect(day).toBe(eventDateText('2026-10-24T00:00:00Z','es'));
  expect(eventDateText('2026-10-24T19:30:00Z','es')).not.toBe(day);
 });
});
