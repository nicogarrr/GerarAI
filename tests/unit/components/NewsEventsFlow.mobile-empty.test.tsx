import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
vi.mock('next/link',()=>({useLinkStatus:()=>({pending:false}),default:({children,...props}:React.AnchorHTMLAttributes<HTMLAnchorElement>)=><a {...props}>{children}</a>}));
// NewsEventsFlow usa getT(): sin cookie el locale es «es».
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: () => undefined }),
    headers: async () => new Headers(),
}));
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';
const view=(props:React.ComponentProps<typeof NewsEventsFlow>)=>NewsEventsFlow(props);
describe('mobile empty news',()=>{
 it('explains an empty lane in the single responsive table without claiming an error',async()=>{
  render(await view({events:[], hasMore:false, lane:'gobierno', page:1, portfolioTickers:[], watchlistTickers:[]}));
  // Tabla responsiva única (2026-11-14): el vacío vive en la fila única, una vez.
  expect(screen.getAllByText('Sin eventos de noticias todavía.')).toHaveLength(1);
  expect(screen.getAllByText('Este carril todavía no tiene noticias disponibles.')).toHaveLength(1);
  expect(screen.getByRole('link', { name: 'Importa una fuente o analiza una noticia manual' })).toHaveAttribute('href','/knowledge?tab=subir');
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
 });
});

describe('página fuera de rango',()=>{
 it('page>1 sin eventos no afirma que el carril esté vacío y enlaza a la primera conservando carril',async()=>{
  render(await view({events:[], hasMore:false, lane:'macro', page:7, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.getAllByText('Esta página ya no tiene noticias.')).toHaveLength(1);
  expect(screen.queryByText('Sin eventos macro disponibles.')).not.toBeInTheDocument();
  expect(screen.queryByText('Este carril todavía no tiene noticias disponibles.')).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Volver a la primera página' })).toHaveAttribute('href','/research/news?lane=macro');
  // El indicador de página se anuncia como página actual (teclado/lector).
  expect(screen.getAllByText('Página 7')[0]).toHaveAttribute('aria-current','page');
 });
 it('en la ficha, el retorno va a la primera página de Fuentes del ticker',async()=>{
  render(await view({events:[], hasMore:false, lane:null, page:4, ticker:'ASTS', inFicha:true, portfolioTickers:[], watchlistTickers:[]}));
  expect(screen.getByRole('link', { name: 'Volver a la primera página' })).toHaveAttribute('href','/research/ASTS?view=fuentes#noticias');
 });
});
