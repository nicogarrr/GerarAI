import {render,screen} from '@testing-library/react';
import {beforeEach,expect,it,vi} from 'vitest';
const m=vi.hoisted(()=>({doc:vi.fn(),chunks:vi.fn(),letters:vi.fn()}));
vi.mock('next/headers',()=>({headers:async()=>new Headers(),cookies:async()=>({get:()=>({value:'es'})})}));
vi.mock('next/navigation',()=>({notFound:()=>{throw new Error('NOT_FOUND');},usePathname:()=>'/inversores/cartas'}));
vi.mock('@/lib/actions/research-tools.actions',()=>({getKnowledgeDocument:m.doc,getKnowledgeDocumentChunkPage:m.chunks,getKnowledgeLetters:m.letters,ingestLettersCorpusNow:vi.fn()}));
vi.mock('@/app/(root)/inversores/_components/LibraryChat',()=>({LibraryChat:()=>null}));
vi.mock('@/components/system/BackendOffline',()=>({default:({retryHref}:{retryHref:string})=> <div role="status">Servicio no disponible<a href={retryHref}>Reintentar</a></div>}));
import Reader from '@/app/(root)/inversores/cartas/[id]/page';
import Letters from '@/app/(root)/inversores/cartas/page';
import {AppError} from '@/lib/types/errors';
const doc=(id:number,extra:Record<string,unknown>={})=>({id,title:'Carta '+id,author:'Warren Buffett',document_type:'fund_letter',status:'ready',publication_date:null,source_url:null,chunk_count:0,...extra});
beforeEach(()=>{vi.resetAllMocks();m.doc.mockResolvedValue(doc(2));m.letters.mockResolvedValue([]);m.chunks.mockResolvedValue([]);});
const read=(id='2',searchParams:Record<string,string>={})=>Reader({params:Promise.resolve({id}),searchParams:Promise.resolve(searchParams)});
it.each(['abc','0','-1'])('id %s no válido corta antes de leer',async id=>{await expect(read(id)).rejects.toThrow('NOT_FOUND');expect(m.doc).not.toHaveBeenCalled();});
it.each([null,doc(2,{document_type:'article'})])('un documento inexistente o no carta no se expone',async value=>{m.doc.mockResolvedValue(value);await expect(read()).rejects.toThrow('NOT_FOUND');});
it('carta sin autor ni texto mantiene ausencia y retorno biblioteca, no acepta inversor no relacionado',async()=>{m.doc.mockResolvedValue(doc(2,{author:null,title:'Carta sin año'}));m.letters.mockRejectedValue(new Error('offline'));render(await read('2',{inversor:'buffett'}));expect(screen.getByRole('link',{name:/Volver/})).toHaveAttribute('href','/inversores/cartas?autor=sin-autor');expect(screen.queryByRole('region',{name:/Texto/})).toBeNull();expect(screen.queryByRole('navigation')).toBeNull();});
it('carta con fuente, vecinos y página fuera de rango conserva contexto verificado',async()=>{m.doc.mockResolvedValue(doc(2,{chunk_count:17,source_url:'https://example.com/source.pdf',title:'Carta 2020'}));m.letters.mockResolvedValue([doc(1,{publication_date:'2025-01-01'}),doc(2,{title:'Carta 2020'}),doc(3,{title:'Carta 2019'})]);m.chunks.mockResolvedValue([{id:1,chunk_index:16,page_number:null,content:'Texto final'}]);render(await read('2',{inversor:'buffett',pagina:'999'}));expect(m.chunks).toHaveBeenCalledWith(2,16,8);expect(screen.getByRole('link',{name:/Volver/})).toHaveAttribute('href','/inversores/buffett?vista=cartas');expect(screen.getByText('Texto final')).toBeInTheDocument();expect(screen.getByRole('link',{name:/PDF/})).toHaveAttribute('href','https://example.com/source.pdf');});
it('página NaN se acota a primera y conserva carta si falla listado opcional',async()=>{m.doc.mockResolvedValue(doc(2,{chunk_count:1}));m.letters.mockRejectedValue(new Error('offline'));m.chunks.mockResolvedValue([{id:1,chunk_index:0,page_number:0,content:'Texto'}]);render(await read('2',{pagina:'NaN'}));expect(m.chunks).toHaveBeenCalledWith(2,0,8);expect(screen.getByText('Texto')).toBeInTheDocument();});
it('offline del lector y lista es explícito, un error ajeno no se oculta',async()=>{m.doc.mockRejectedValue(new AppError('down','RESEARCH_API_ERROR',503));render(await read());expect(screen.getByRole('status')).toBeInTheDocument();m.letters.mockRejectedValue(new AppError('down','RESEARCH_API_ERROR',503));const x=await Letters({searchParams:Promise.resolve({})});expect(x).toBeTruthy();m.doc.mockRejectedValue(new Error('bug'));await expect(read()).rejects.toThrow('bug');m.letters.mockRejectedValue(new Error('bug'));await expect(Letters({searchParams:Promise.resolve({})})).rejects.toThrow('bug');});
it('selección autor y publicación no se confunde con año escrito en título',async()=>{m.letters.mockResolvedValue([doc(1,{author:'Charlie Munger',publication_date:'2026-01-01'}),doc(2,{author:'Warren Buffett',title:'Carta sin año',publication_date:'2026-02-01'})]);render(await Letters({searchParams:Promise.resolve({autor:'warren-buffett'})}));expect(screen.getByRole('heading',{level:2,name:'Warren Buffett'})).toBeInTheDocument();expect(screen.getByText(/2026-02-01/)).toBeInTheDocument();expect(screen.queryByText(/el título dice/)).toBeNull();});

it('carta vecina conserva inversor, vuelve a su ficha y no arrastra la página de lectura', async () => {
    const docs = [doc(1, { publication_date: '2025-02-01' }), doc(2, { publication_date: '2024-02-01', chunk_count: 16 }),
        doc(3, { publication_date: '2023-02-01' })];
    m.doc.mockResolvedValueOnce(docs[1]).mockResolvedValueOnce(docs[2]);
    m.letters.mockResolvedValue(docs);
    const first = render(await read('2', { inversor: 'buffett', pagina: '2' }));
    expect(screen.getByRole('link', { name: /Carta 1/ })).toHaveAttribute('href', '/inversores/cartas/1?inversor=buffett');
    const next = new URL((screen.getByRole('link', { name: /Carta 3/ }) as HTMLAnchorElement).href);
    expect(next.pathname + next.search).toBe('/inversores/cartas/3?inversor=buffett');
    first.unmount();
    render(await read(next.pathname.split('/').pop(), Object.fromEntries(next.searchParams)));
    expect(screen.getByRole('link', { name: /Volver/ })).toHaveAttribute('href', '/inversores/buffett?vista=cartas');
});

it('no hereda un inversor ajeno ni lo deduce solo del título en una carta vecina', async () => {
    m.letters.mockResolvedValue([doc(2), doc(3)]);
    render(await read('2', { inversor: 'munger' }));
    expect(screen.getByRole('link', { name: /Carta 3/ })).toHaveAttribute('href', '/inversores/cartas/3');
    expect(screen.getByRole('link', { name: /Volver/ })).toHaveAttribute('href', '/inversores/cartas?autor=warren-buffett');
});

it('reintentar tras el fallo de la página conserva solo los parámetros verificados', async () => {
    m.doc.mockResolvedValue(doc(2, { chunk_count: 17 }));
    m.chunks.mockRejectedValue(new AppError('down', 'RESEARCH_API_ERROR', 503));
    const first = render(await read('2', { inversor: 'buffett', pagina: '3' }));
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/inversores/cartas/2?inversor=buffett&pagina=3');
    first.unmount();
    render(await read('2', { inversor: 'munger', pagina: '999' }));
    expect(screen.getByRole('link', { name: 'Reintentar' })).toHaveAttribute('href', '/inversores/cartas/2?pagina=3');
});

it('reintentar antes de leer la carta conserva la pista conocida y vuelve a comprobarla al recuperar', async () => {
    m.doc.mockRejectedValueOnce(new AppError('down', 'RESEARCH_API_ERROR', 503))
        .mockResolvedValueOnce(doc(2, { author: 'Charlie Munger', chunk_count: 16 }));
    const first = render(await read('2', { inversor: 'buffett', pagina: '2' }));
    const retry = new URL((screen.getByRole('link', { name: 'Reintentar' }) as HTMLAnchorElement).href);
    expect(retry.pathname + retry.search).toBe('/inversores/cartas/2?inversor=buffett&pagina=2');
    first.unmount();
    render(await read('2', Object.fromEntries(retry.searchParams)));
    expect(m.chunks).toHaveBeenCalledWith(2, 8, 8);
    expect(screen.getByRole('link', { name: /Volver/ })).toHaveAttribute('href', '/inversores/cartas?autor=charlie-munger');
});

it('no propone cartas de otro autor si el catálogo y el documento ya no coinciden', async () => {
    m.letters.mockResolvedValue([doc(2, { author: 'Charlie Munger' }), doc(3, { author: 'Charlie Munger' })]);
    render(await read('2', { inversor: 'buffett' }));
    expect(screen.queryByRole('link', { name: /Carta 3/ })).toBeNull();
    expect(screen.getByRole('link', { name: /Volver/ })).toHaveAttribute('href', '/inversores/buffett?vista=cartas');
});
