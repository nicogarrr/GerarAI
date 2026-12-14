// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: async () => true }),
    AiAvailabilityNotice: () => null,
}));
import {renderToString} from 'react-dom/server';
import {act,render,screen,waitFor,fireEvent} from '@testing-library/react';
import {expect,it,vi} from 'vitest';
vi.mock('next/navigation',()=>({useSearchParams:()=>new URLSearchParams(),usePathname:()=>'/knowledge'}));
vi.mock('@/lib/actions/brain.actions',()=>({chatWithPortfolio:vi.fn()}));
vi.mock('@/lib/research/assistant-actions',()=>({askResearchAssistantAction:vi.fn()}));
vi.mock('@/lib/actions/knowledge-chat.actions',()=>({askKnowledge:vi.fn(),askKnowledgeResult:vi.fn(async()=>({ok:true,answer:{status:'sin_datos',retrieval:'solo_texto',message:null,answers:[]}}))}));
vi.mock('@/components/search/TickerSearchInput',()=>({TickerSearchInput:()=>null}));
import {LibraryChat} from '@/app/(root)/inversores/_components/LibraryChat';
import {GlobalBrain} from '@/components/brain/GlobalBrain';
import HeaderBrainButton from '@/components/brain/HeaderBrainButton';

// El panel es un chunk diferido: bajo carga (suite completa) tarda; plazos amplios.
// En la Biblioteca el Cerebro sigue el patrón del resto de la app: acceso
// en cabecera, plegado, y se abre a demanda con el contexto de la página.
it('starts collapsed: no embedded panel; the header trigger asks the library',async()=>{
 Element.prototype.scrollTo=vi.fn();
 render(<><a href="/portfolio">Cartera</a><HeaderBrainButton/><LibraryChat scope="letters" authors={['Buffett']} label="Preguntar a la biblioteca"/><GlobalBrain userId="fixture"/></>);
 const trigger=await screen.findByRole('button',{name:'Abrir el cerebro'});
 // El observador recoge el marcador de contexto (microtarea del MO).
 await act(async()=>{});
 expect(screen.queryByRole('region',{name:'Cerebro GerarAI'})).toBeNull();
 expect(screen.queryByRole('dialog')).toBeNull();
 expect(document.body.style.overflow).not.toBe('hidden');
 fireEvent.click(trigger);
 const dialog=await screen.findByRole('dialog',{name:'Cerebro GerarAI'},{timeout:10000});
 expect(dialog.tagName).toBe('DIALOG');
 expect(dialog).not.toHaveAttribute('aria-modal');
 expect(dialog).toHaveTextContent('Cartas · Doctrina, no datos actuales de empresas');
 fireEvent.click(screen.getByText('Autor y análisis'));
 expect(screen.getByLabelText('Autor')).toBeInTheDocument();
 fireEvent.click(screen.getByRole('button',{name:'Cerrar el cerebro'}));
 await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
},20000);

it('the page button and the header event open the same panel with the library context',async()=>{
 Element.prototype.scrollTo=vi.fn();
 render(<><LibraryChat scope="library" label="Preguntar a la biblioteca"/><GlobalBrain userId="fixture"/></>);
 await act(async()=>{});
 fireEvent.click(screen.getByRole('button',{name:'Preguntar a la biblioteca'}));
 expect(await screen.findByRole('dialog',{name:'Cerebro GerarAI'},{timeout:10000})).toHaveTextContent('Biblioteca · Doctrina');
 fireEvent.click(screen.getByRole('button',{name:'Cerrar el cerebro'}));
 await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
 // BottomNav (móvil): evento sin detalle; conserva el contexto de la página.
 act(()=>{window.dispatchEvent(new Event('gerarai:open-brain'));});
 expect(await screen.findByRole('dialog',{name:'Cerebro GerarAI'},{timeout:10000})).toHaveTextContent('Biblioteca · Doctrina');
 await waitFor(()=>expect(screen.getAllByLabelText('Pregunta al cerebro')).toHaveLength(1));
},20000);

it('SSR carries no portal target or reserved panel height',()=>{
 const html=renderToString(<LibraryChat scope="library" label="Preguntar a la biblioteca"/>);
 expect(html).not.toContain('brain-library-slot');
 expect(html).not.toContain('h-[min(780px,80dvh)]');
});
