import {fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
const action=vi.fn(),poll=vi.fn(),refresh=vi.fn(),success=vi.fn(),warning=vi.fn(),showError=vi.fn();
afterEach(()=>{vi.useRealTimers();vi.clearAllMocks();});
vi.mock('next/navigation',()=>({useRouter:()=>({refresh})}));
vi.mock('@/lib/actions/dca-signals.actions',()=>({startDcaManualJob:()=>action(),getDcaManualJob:()=>poll()}));
vi.mock('sonner',()=>({toast:{success:(x:string)=>success(x),warning:(x:string)=>warning(x)}}));
vi.mock('@/lib/toast',()=>({showErrorToast:(...args:unknown[])=>showError(...args)}));
import DcaEvaluateButton from '@/components/watchlist/DcaEvaluateButton';
it('solo pide una tanda, bloquea durante ejecución y muestra pendientes',async()=>{
 vi.useFakeTimers({shouldAdvanceTime:true});
 poll.mockResolvedValue({success:true,status:'ok',summary:{evaluated:10,alerted:[],skipped:[],pending_remaining:13}});
 let resolve!: (v:unknown)=>void;action.mockReturnValue(new Promise(r=>{resolve=r}));render(<DcaEvaluateButton/>);
 const button=screen.getByRole('button',{name:'Ejecutar pendientes ahora'});fireEvent.click(button);
 expect(button).toBeDisabled();
 resolve({success:true,runId:123});
 await vi.advanceTimersByTimeAsync(5100);
 await waitFor(()=>expect(refresh).toHaveBeenCalledTimes(1));
 expect(action).toHaveBeenCalledTimes(1);expect(success).toHaveBeenCalledWith(expect.stringContaining('13 pendientes'));
 expect(screen.getByRole('link')).toHaveAttribute('href','/plan');
});

it('no anuncia éxito completo cuando hay errores por empresa',async()=>{
 vi.useFakeTimers({shouldAdvanceTime:true});
 action.mockResolvedValue({success:true,runId:124});
 poll.mockResolvedValue({success:true,status:'ok',summary:{evaluated:0,alerted:[],skipped:[],errors:[{symbol:'AAPL',error:'TimeoutError'}],pending_remaining:0}});
 render(<DcaEvaluateButton/>);fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await vi.advanceTimersByTimeAsync(5100);
 await waitFor(()=>expect(refresh).toHaveBeenCalledTimes(1));
 expect(success).not.toHaveBeenCalled();
 expect(warning).toHaveBeenCalledWith(expect.stringContaining('1 empresa con errores'));
});

it('fallo de red: el toast ofrece Reintentar que repite la evaluación',async()=>{
 vi.useFakeTimers({shouldAdvanceTime:true});
 action.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({success:true,runId:126});
 poll.mockResolvedValue({success:true,status:'ok',summary:{evaluated:1,alerted:[],skipped:[],pending_remaining:0}});
 render(<DcaEvaluateButton/>);
 fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await waitFor(()=>expect(showError).toHaveBeenCalledTimes(1));
 // El toast se muestra antes del finally que libera loading: sin esperar, Reintentar puede toparse con la guarda de busy.
 await waitFor(()=>expect(document.querySelector('button[aria-busy="true"]')).toBeNull());
 const retry=showError.mock.calls[0][1].onRetry as ()=>void;
 retry();
 await vi.advanceTimersByTimeAsync(5100);
 await waitFor(()=>expect(action).toHaveBeenCalledTimes(2));
 expect(success).toHaveBeenCalled();
});

it('Reintentar con una evaluación en curso no duplica el envío',async()=>{
 action.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValue(new Promise(()=>{}));
 render(<DcaEvaluateButton/>);
 fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await waitFor(()=>expect(showError).toHaveBeenCalledTimes(1));
 // El toast se muestra antes del finally que libera loading: sin esperar, Reintentar puede toparse con la guarda de busy.
 await waitFor(()=>expect(document.querySelector('button[aria-busy="true"]')).toBeNull());
 fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await waitFor(()=>expect(action).toHaveBeenCalledTimes(2));
 const retry=showError.mock.calls[0][1].onRetry as ()=>void;
 await retry();
 expect(action).toHaveBeenCalledTimes(2);
});

it('el backend rechaza el arranque: el Reintentar del toast vuelve a intentarlo',async()=>{
 action.mockResolvedValueOnce({success:false,message:'Failed to fetch'}).mockResolvedValue({success:true,runId:127});
 render(<DcaEvaluateButton/>);
 fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await waitFor(()=>expect(showError).toHaveBeenCalledTimes(1));
 // El toast se muestra antes del finally que libera loading: sin esperar, Reintentar puede toparse con la guarda de busy.
 await waitFor(()=>expect(document.querySelector('button[aria-busy="true"]')).toBeNull());
 expect(showError.mock.calls[0][0]).toBe('Failed to fetch');
 const retry=showError.mock.calls[0][1].onRetry as ()=>void;
 retry();
 await waitFor(()=>expect(action).toHaveBeenCalledTimes(2));
});

it('la tanda termina en fallo: el Reintentar del toast repite la evaluación',async()=>{
 vi.useFakeTimers({shouldAdvanceTime:true});
 action.mockResolvedValueOnce({success:true,runId:128}).mockResolvedValue({success:true,runId:129});
 poll.mockResolvedValue({success:false,status:'error',message:'Failed to fetch'});
 render(<DcaEvaluateButton/>);
 fireEvent.click(screen.getByRole('button',{name:'Ejecutar pendientes ahora'}));
 await vi.advanceTimersByTimeAsync(5100);
 await waitFor(()=>expect(showError).toHaveBeenCalledTimes(1));
 // El toast se muestra antes del finally que libera loading: sin esperar, Reintentar puede toparse con la guarda de busy.
 await waitFor(()=>expect(document.querySelector('button[aria-busy="true"]')).toBeNull());
 const retry=showError.mock.calls[0][1].onRetry as ()=>void;
 retry();
 await waitFor(()=>expect(action).toHaveBeenCalledTimes(2));
});
