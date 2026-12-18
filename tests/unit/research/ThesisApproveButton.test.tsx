import {act,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
const m=vi.hoisted(()=>({approve:vi.fn(),refresh:vi.fn(),success:vi.fn(),warning:vi.fn(),info:vi.fn(),error:vi.fn()}));
vi.mock('next/navigation',()=>({useRouter:()=>({refresh:m.refresh})}));
vi.mock('@/lib/actions/thesis-jobs.actions',()=>({approveThesis:m.approve}));
vi.mock('sonner',()=>({toast:{success:m.success,warning:m.warning,info:m.info}}));
vi.mock('@/lib/toast',()=>({showErrorToast:m.error}));
vi.mock('@/lib/utils/scroll-anchor',()=>({preserveScrollPosition:(run:()=>void)=>run()}));
import ThesisApproveButton from '@/components/research/ThesisApproveButton';
beforeEach(()=>vi.clearAllMocks());
describe('manual thesis approval controls',()=>{
 it.each(['insufficient_data','draft_failed_audit'])('blocks both decisions on nonapprovable version %s',status=>{
  render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} latestStatus={status} latestVersion={3}/>);
  expect(screen.getByRole('button',{name:'Aprobar tesis'})).toBeDisabled();expect(screen.getByText(/La v3 no se puede publicar/)).toBeVisible();const reject=screen.getByRole('button',{name:'Rechazar'});expect(reject).toBeDisabled();expect(reject.getAttribute('aria-describedby')).toBe(screen.getByText(/La v3 no se puede publicar/).id);
 });
 it.each([
   [{contentState:'empty'},/sin contenido suficiente/],
   [{withheld:true},/valoración retenida/],
   [{latestStatus:'blocked'},/estado no publicable/],
   [{inferredInputs:true},/inputs inferidos sin verificar/],
   [{valuationPublishable:false},/la valoración no es publicable/],
   [{missingInputs:2},/faltan inputs del modelo/],
   [{evidenceDegraded:true},/evidencia documental está incompleta/],
   [{rating:'blocked'},/la valoración no es publicable/],
  ] as const)('blocks approve with an accessible reason for %o',(extra,reason)=>{
   render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} latestStatus="draft" latestVersion={3} {...extra}/>);
   const approve=screen.getByRole('button',{name:'Aprobar tesis'});
   expect(approve).toBeDisabled();
   const note=screen.getByText(reason);
   expect(note).toBeVisible();
   expect(approve.getAttribute('aria-describedby')).toBe(note.id);
   const reject=screen.getByRole('button',{name:'Rechazar'});
   expect(reject).toBeDisabled();
   expect(reject.getAttribute('aria-describedby')).toBe(note.id);
  });
 it('blocks absent versions and identifies an already published version',()=>{
  const v=render(<ThesisApproveButton ticker="TEST" contentState="present" disabled/>);expect(screen.getByText('Sin versiones de tesis que aprobar o rechazar.')).toBeVisible();expect(screen.getByRole('button',{name:'Rechazar'})).toBeDisabled();
  v.rerender(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} latestStatus="published" latestVersion={4}/>);expect(screen.getByRole('button',{name:'Publicada v4'})).toBeDisabled();
  // Retirar una ya publicada sigue siendo posible aunque su contenido no sea publicable.
  expect(screen.getByRole('button',{name:'Rechazar'})).toBeEnabled();
 });
 it('blocks both decisions until real content is verified',()=>{
  render(<ThesisApproveButton ticker="TEST" thesisVersionId={70} latestStatus="draft" latestVersion={3}/>);
  expect(screen.getByRole('button',{name:'Aprobar tesis'})).toBeDisabled();
  expect(screen.getByRole('button',{name:'Rechazar'})).toBeDisabled();
  expect(screen.getByText(/sin contenido suficiente/)).toBeVisible();
 });
 it.each(['indexed','unchanged','failed',undefined])('reports actual library indexing outcome %s',async status=>{
  m.approve.mockResolvedValue({decision:'approved',version:3,knowledge_sync:status?{status}:undefined});render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70}/>);
  fireEvent.click(screen.getByRole('button',{name:'Aprobar tesis'}));await waitFor(()=>expect(m.refresh).toHaveBeenCalledOnce());
  expect(m.approve).toHaveBeenCalledWith('TEST','approved',70);
  if(status==='failed')expect(m.warning).toHaveBeenCalledWith('Tesis v3 aprobada, pero no se pudo indexar en la Biblioteca');
  else expect(m.success).toHaveBeenCalledWith(status==='indexed'?'Tesis v3 aprobada y añadida a la Biblioteca':status==='unchanged'?'Tesis v3 aprobada; ya estaba en la Biblioteca':'Tesis v3 aprobada');
 });
 it('requires explicit confirmation of risk and can cancel without side effects',async()=>{
  m.approve.mockResolvedValue({decision:'approved',version:3});render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} riskNotes={['Faltan fuentes']}/>);
  fireEvent.click(screen.getByRole('button',{name:'Aprobar tesis'}));expect(screen.getByRole('alert')).toHaveTextContent('Faltan fuentes');expect(m.approve).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Cancelar'}));expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Aprobar tesis'}));fireEvent.click(screen.getByRole('button',{name:'Publicar igualmente'}));await waitFor(()=>expect(m.refresh).toHaveBeenCalledOnce());
 });
 it.each(['removed',undefined])('rejection reports removal honestly and preserves older publication (%s)',async status=>{
  m.approve.mockResolvedValue({decision:'rejected',version:3,knowledge_sync:status?{status}:undefined});render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} latestVersion={3} olderPublishedVersion={2}/>);
  fireEvent.click(screen.getByRole('button',{name:'Rechazar'}));expect(screen.getByRole('alert')).toHaveTextContent('Rechazar la v3 cambia su estado a rechazada y la retira de la Biblioteca.');expect(m.approve).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Rechazar igualmente'}));await waitFor(()=>expect(m.refresh).toHaveBeenCalledOnce());
  expect(m.success).toHaveBeenCalledWith(status==='removed'?'Tesis v3 rechazada y retirada de la Biblioteca':'Tesis v3 rechazada');expect(m.info).toHaveBeenCalledWith('La v2 sigue publicada: rechazar solo afecta a la última versión.');
 });
 it('requiere confirmación para rechazar y puede cancelar sin efectos',()=>{
  render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70} latestVersion={3}/>);
  fireEvent.click(screen.getByRole('button',{name:'Rechazar'}));
  expect(screen.getByRole('alert')).toHaveTextContent('Rechazar la v3 cambia su estado a rechazada y la retira de la Biblioteca.');
  expect(m.approve).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Cancelar'}));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(m.approve).not.toHaveBeenCalled();
 });
 it.each([
  ['Aprobar tesis','Publicar igualmente','approved'],
  ['Rechazar','Rechazar igualmente','rejected'],
 ] as const)('requires a fresh %s confirmation after the displayed version changes',async (initial,confirm,decision)=>{
  const props={ticker:'TEST',contentState:'present' as const,latestStatus:'draft',riskNotes:['Faltan fuentes']};
  const view=render(<ThesisApproveButton {...props} thesisVersionId={70} latestVersion={3}/>);
  fireEvent.click(screen.getByRole('button',{name:initial}));
  expect(screen.getByRole('button',{name:confirm})).toBeInTheDocument();
  view.rerender(<ThesisApproveButton {...props} thesisVersionId={71} latestVersion={4}/>);
  expect(screen.queryByRole('button',{name:confirm})).not.toBeInTheDocument();
  expect(m.approve).not.toHaveBeenCalled();
  view.rerender(<ThesisApproveButton {...props} thesisVersionId={70} latestVersion={3}/>);
  expect(screen.queryByRole('button',{name:confirm})).not.toBeInTheDocument();
  view.rerender(<ThesisApproveButton {...props} thesisVersionId={71} latestVersion={4}/>);
  m.approve.mockResolvedValue({decision,version:4});
  fireEvent.click(screen.getByRole('button',{name:initial}));
  await act(async()=>fireEvent.click(screen.getByRole('button',{name:confirm})));
  expect(m.approve).toHaveBeenCalledExactlyOnceWith('TEST',decision,71);
 });
 it('drops an open publish confirmation when the same displayed version becomes ineligible',()=>{
  const props={ticker:'TEST',contentState:'present' as const,thesisVersionId:70,riskNotes:['Faltan fuentes'],latestVersion:3};
  const view=render(<ThesisApproveButton {...props} latestStatus="draft"/>);
  fireEvent.click(screen.getByRole('button',{name:'Aprobar tesis'}));
  view.rerender(<ThesisApproveButton {...props} latestStatus="insufficient_data"/>);
  expect(screen.queryByRole('button',{name:'Publicar igualmente'})).not.toBeInTheDocument();
  expect(screen.getByRole('button',{name:'Aprobar tesis'})).toBeDisabled();
  expect(m.approve).not.toHaveBeenCalled();
 });
 it('does not carry the confirmation into another company',()=>{
  const props={thesisVersionId:70,latestVersion:3};
  const view=render(<ThesisApproveButton {...props} ticker="TEST" contentState="present"/>);
  fireEvent.click(screen.getByRole('button',{name:'Rechazar'}));
  view.rerender(<ThesisApproveButton {...props} ticker="OTHER"/>);
  expect(screen.queryByRole('button',{name:'Rechazar igualmente'})).not.toBeInTheDocument();
  expect(m.approve).not.toHaveBeenCalled();
 });
 it('blocks both decisions while pending and allows failed request retry',async()=>{
  let reject!:(e:Error)=>void;const error=Error('Offline');m.approve.mockReturnValueOnce(new Promise((_,r)=>reject=r)).mockResolvedValueOnce({decision:'rejected',version:3});
  render(<ThesisApproveButton ticker="TEST" contentState="present" thesisVersionId={70}/>);fireEvent.click(screen.getByRole('button',{name:'Rechazar'}));fireEvent.click(screen.getByRole('button',{name:'Rechazar igualmente'}));expect(screen.getByRole('button',{name:'Rechazando…'})).toBeDisabled();expect(screen.getByRole('button',{name:'Aprobar tesis'})).toBeDisabled();
  await act(async()=>reject(error));expect(m.error).toHaveBeenCalledWith(error,{onRetry:expect.any(Function)});expect(m.refresh).not.toHaveBeenCalled();
  await act(async()=>m.error.mock.calls[0][1].onRetry());
  expect(m.approve).toHaveBeenCalledOnce();
  expect(screen.getByRole('button',{name:'Rechazar igualmente'})).toBeInTheDocument();
  await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Rechazar igualmente'})));
  expect(m.refresh).toHaveBeenCalledOnce();expect(m.info).not.toHaveBeenCalled();
 });
 it.each(['navigation','unmount','eligibility'] as const)('does not offer retry after a deferred failure and %s',async change=>{
  let reject!:(e:Error)=>void;
  const error=Error('Offline');
  m.approve.mockReturnValueOnce(new Promise((_,r)=>reject=r));
  const props={ticker:'TEST',contentState:'present' as const,thesisVersionId:70,latestVersion:3,latestStatus:'draft',riskNotes:['Faltan fuentes']};
  const view=render(<ThesisApproveButton {...props}/>);
  fireEvent.click(screen.getByRole('button',{name:'Aprobar tesis'}));
  fireEvent.click(screen.getByRole('button',{name:'Publicar igualmente'}));
  if(change==='unmount') view.unmount();
  else if(change==='navigation') view.rerender(<ThesisApproveButton {...props} ticker="OTHER" thesisVersionId={71}/>);
  else view.rerender(<ThesisApproveButton {...props} latestStatus="insufficient_data"/>);
  await act(async()=>reject(error));
  expect(m.error).toHaveBeenCalledExactlyOnceWith(error);
  expect(m.approve).toHaveBeenCalledExactlyOnceWith('TEST','approved',70);
  expect(m.refresh).not.toHaveBeenCalled();
 });
 it('invalidates an already visible retry after leaving and returning to the original target',async()=>{
  const props={ticker:'TEST',contentState:'present' as const,thesisVersionId:70,latestVersion:3};
  m.approve.mockRejectedValueOnce(Error('Offline'));
  const view=render(<ThesisApproveButton {...props}/>);
  fireEvent.click(screen.getByRole('button',{name:'Rechazar'}));
  await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Rechazar igualmente'})));
  const retry=m.error.mock.calls[0][1].onRetry;
  view.rerender(<ThesisApproveButton {...props} ticker="OTHER" thesisVersionId={71}/>);
  view.rerender(<ThesisApproveButton {...props}/>);
  await act(async ()=>retry());
  expect(m.approve).toHaveBeenCalledExactlyOnceWith('TEST','rejected',70);
  expect(screen.queryByRole('button',{name:'Rechazar igualmente'})).not.toBeInTheDocument();
 });

 it.each([
  ['Aprobar tesis', null, 'approved', 'failed', 'ticker'],
  ['Rechazar', 'Rechazar igualmente', 'rejected', 'removed', 'unmount'],
  ['Rechazar', 'Rechazar igualmente', 'rejected', 'removed', 'version'],
 ] as const)('does not refresh or toast when delayed %s success no longer belongs to the view (%s, %s, %s, %s)',async (initial,confirm,decision,status,change)=>{
  const result={decision,version:3,knowledge_sync:{status}};
  let resolve!:(value:typeof result)=>void;
  m.approve.mockReturnValueOnce(new Promise(r=>resolve=r));
  const props={ticker:'TEST',contentState:'present' as const,thesisVersionId:70,latestVersion:3,olderPublishedVersion:2};
  const view=render(<ThesisApproveButton {...props}/>);
  fireEvent.click(screen.getByRole('button',{name:initial}));
  if(confirm) fireEvent.click(screen.getByRole('button',{name:confirm}));
  if(change==='unmount') view.unmount();
  else if(change==='ticker') view.rerender(<ThesisApproveButton {...props} ticker="OTHER"/>);
  else view.rerender(<ThesisApproveButton {...props} thesisVersionId={71} latestVersion={4}/>);
  await act(async()=>resolve(result));
  expect(m.approve).toHaveBeenCalledExactlyOnceWith('TEST',decision,70);
  expect([m.refresh.mock.calls,m.success.mock.calls,m.warning.mock.calls,m.info.mock.calls]).toEqual([[],[],[],[]]);
 });

});
