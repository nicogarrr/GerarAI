import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LetterReaderPage from '@/app/(root)/inversores/cartas/[id]/page';
const mocks=vi.hoisted(()=>({document:vi.fn(),chunks:vi.fn()}));
vi.mock('@/lib/actions/research-tools.actions',()=>({getKnowledgeDocument:mocks.document,getKnowledgeDocumentChunkPage:mocks.chunks}));
vi.mock('next/link',()=>({default:({children,...props}:React.AnchorHTMLAttributes<HTMLAnchorElement>)=><a {...props}>{children}</a>}));
vi.mock('next/headers',()=>({cookies:async()=>({get:()=>undefined}), headers: async () => new Headers() }));
vi.mock('next/navigation',()=>({notFound:()=>{throw Error('NOT_FOUND');}}));
vi.mock('@/app/(root)/inversores/_components/LibraryChat',()=>({LibraryChat:()=>null}));
vi.mock('@/app/(root)/inversores/_components/Pagination',()=>({Pagination:()=>null}));
vi.mock('@/components/system/BackendOffline',()=>({default:()=>null}));
describe('letter reader breadcrumb',()=>{
 beforeEach(()=>{window.history.replaceState({},'', '/inversores/cartas/987');mocks.chunks.mockResolvedValue([]);});
 it('publishes the loaded title, not a presumed seed ID',async()=>{
  mocks.document.mockResolvedValue({id:987,title:'Carta de prueba 2031',document_type:'fund_letter',chunk_count:0,author:'Autora de prueba'});
  render(await LetterReaderPage({params:Promise.resolve({id:'987'}),searchParams:Promise.resolve({})}));
  expect(mocks.document).toHaveBeenCalledWith(987);
  // Contrato vigente: el título cargado se publica como H1 de la página.
  // Las migas no repiten la página actual (Breadcrumbs.tsx, decisión
  // 2026-12-13) y el publicador pageBreadcrumb nunca existió en producto.
  expect(screen.getByRole('heading',{level:1,name:'Carta de prueba 2031'})).toBeVisible();
 });
 it('rejects non-letter documents without publishing a title',async()=>{
  mocks.document.mockResolvedValue({id:987,title:'Un libro',document_type:'book',chunk_count:0});
  await expect(LetterReaderPage({params:Promise.resolve({id:'987'}),searchParams:Promise.resolve({})})).rejects.toThrow('NOT_FOUND');
  expect(document.documentElement.dataset.pageBreadcrumb).toBeUndefined();
 });
});
