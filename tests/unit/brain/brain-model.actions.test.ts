import {beforeEach, expect, it, vi} from 'vitest';
import type { AiAvailability } from '@/lib/actions/ai-availability.actions';
const {request,user,availability}=vi.hoisted(()=>({request:vi.fn(),user:vi.fn(),availability:vi.fn()}));
vi.mock('@/lib/actions/ai-availability.actions',()=>({getAiAvailability:availability}));
vi.mock('@/lib/research/client',()=>({researchRequest:request,jsonBody:JSON.stringify}));
vi.mock('@/lib/auth/require-user',()=>({requireAuthenticatedUser:user}));
vi.mock('@/lib/research/backend-error-locale',()=>({requestLocale:async()=>'es'}));
import {chatWithPortfolio} from '@/lib/actions/brain.actions';
import {AppError,ExternalAPIError} from '@/lib/types/errors';
const ready: AiAvailability = {
  feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed',
  retry_after_seconds: null, resets_at: null,
};
beforeEach(() => {
  // Las respuestas y los errores de transporte de estos casos son del POST, no del preflight.
  availability.mockReset().mockResolvedValue(ready);
  request.mockReset().mockResolvedValue({answer:'ok',blocked:false,proposed_actions:[],sources:[]});
  user.mockReset().mockResolvedValue({id:'u1'});
});
it('omits model by default and forwards only explicitly allowed selection',async()=>{
 await chatWithPortfolio('Consulta','u1');expect(JSON.parse(request.mock.calls[0][1].body)).not.toHaveProperty('model');
 await chatWithPortfolio('Consulta','u1',null,[], 'hy4-flash-free');expect(JSON.parse(request.mock.calls[1][1].body).model).toBe('hy4-flash-free');
 expect(request.mock.calls[1][0]).toBe('/api/chat');
 expect(availability).toHaveBeenCalledTimes(1);
 expect(availability).toHaveBeenCalledWith('chat');
});
it('keeps a legacy explicit Hy4 429 separate from the default provider quota', async () => {
  availability.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota' });
  request.mockRejectedValueOnce(new AppError('internal-only', 'RESEARCH_API_ERROR', 429, { retryAfterSeconds: 180 }));
  const result = await chatWithPortfolio('Consulta', 'u1', null, [], 'hy4-flash-free');
  expect(result).toMatchObject({ rateLimited: true, quotaExhausted: false, retryAfterSeconds: 180 });
  expect(availability).not.toHaveBeenCalled();
  expect(request).toHaveBeenCalledOnce();
});
it('rejects forged models, short questions and other users before a backend request',async()=>{
 await expect(chatWithPortfolio('Consulta','other')).rejects.toThrow();
 await expect(chatWithPortfolio('  ','u1')).rejects.toThrow();
 await expect(chatWithPortfolio('Consulta','u1',null,[], 'other' as 'hy4-flash-free')).rejects.toThrow();
 expect(availability).not.toHaveBeenCalled();
 expect(request).not.toHaveBeenCalled();
});
it('does not send the question or history when the preflight confirms a pause', async () => {
  availability.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota' });
  const result = await chatWithPortfolio('Consulta', 'u1', null, [{ role: 'user', content: 'previa' }]);
  expect(availability).toHaveBeenCalledWith('chat');
  expect(request).not.toHaveBeenCalled();
  expect(result).toMatchObject({ success: false, transportFailed: false, citations: [] });
});
it('lets chat answer once if availability is unknown', async () => {
  availability.mockRejectedValueOnce(new Error('offline'));
  const result = await chatWithPortfolio('Consulta', 'u1');
  expect(request).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledWith('/api/chat', expect.objectContaining({ method: 'POST' }));
  expect(result.success).toBe(true);
});
it('keeps context, histories and blocked replies',async()=>{
 const page={path:'/portfolio',label:'Cartera',ticker:null};
 request.mockResolvedValue({answer:'bloqueado',blocked:true,proposed_actions:[],sources:[],context:{...page,company_name:null,company_resolved:false}});
 const result=await chatWithPortfolio('Consulta','u1',page,[{role:'user',content:'previa'}]);expect(result.success).toBe(false);expect(result.context?.path).toBe('/portfolio');
 expect(JSON.parse(request.mock.calls[0][1].body).history).toEqual([{role:'user',content:'previa'}]);
});
it('passes confidence and proposed-action targets through, and never shows an uncomputed 0',async()=>{
 request.mockResolvedValue({answer:'ok',blocked:false,proposed_actions:['Crear la primera tesis para AAPL'],proposed_action_targets:[{label:'Crear la primera tesis para AAPL',href:'/research/AAPL/tesis'}],confidence:0.72,sources:[]});
 const result=await chatWithPortfolio('Consulta','u1');
 expect(result.confidence).toBe(0.72);
 expect(result.proposedActionTargets).toEqual([{label:'Crear la primera tesis para AAPL',href:'/research/AAPL/tesis'}]);
 expect(result.proposedActions).toEqual(['Crear la primera tesis para AAPL']);
 // Sin confianza calculada el panel no muestra número: 0 o ausente -> null.
 request.mockResolvedValue({answer:'ok',blocked:false,proposed_actions:[],confidence:0,sources:[]});
 expect((await chatWithPortfolio('Consulta','u1')).confidence).toBeNull();
 request.mockResolvedValue({answer:'ok',blocked:false,proposed_actions:[],sources:[]});
 const noConfidence=await chatWithPortfolio('Consulta','u1');
 expect(noConfidence.confidence).toBeNull();
 expect(noConfidence.proposedActionTargets).toEqual([]);
});
it('transport failures return empty actions and no confidence',async()=>{
 request.mockRejectedValueOnce(new AppError('private detail','RESEARCH_API_ERROR',503));
 const result=await chatWithPortfolio('Consulta','u1');
 expect(result.success).toBe(false);
 expect(result.proposedActions).toEqual([]);
 expect(result.proposedActionTargets).toEqual([]);
 expect(result.confidence).toBeNull();
});
it('maps known transport failures but does not hide auth or validation errors',async()=>{
 for(const code of [429,504,502,503]){request.mockRejectedValueOnce(new AppError('private detail','RESEARCH_API_ERROR',code));const result=await chatWithPortfolio('Consulta','u1');expect(result.success).toBe(false);expect(result.message).not.toContain('private detail');}
 request.mockRejectedValueOnce(new ExternalAPIError('timeout','research',new DOMException('slow','TimeoutError')));expect((await chatWithPortfolio('Consulta','u1')).message).toContain('tarda');
 request.mockRejectedValueOnce(new ExternalAPIError('offline','research',new Error('offline')));expect((await chatWithPortfolio('Consulta','u1')).success).toBe(false);
 request.mockRejectedValueOnce(new Error('unexpected'));await expect(chatWithPortfolio('Consulta','u1')).rejects.toThrow('unexpected');
 request.mockRejectedValueOnce(new AppError('denied','RESEARCH_API_ERROR',401));await expect(chatWithPortfolio('Consulta','u1')).rejects.toThrow('denied');
});
