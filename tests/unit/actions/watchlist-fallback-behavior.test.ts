import { beforeEach, describe, expect, it, vi } from 'vitest';
const m=vi.hoisted(()=>({request:vi.fn(),quote:vi.fn(),basics:vi.fn(),light:vi.fn()}));
vi.mock('next/cache',()=>({revalidatePath:vi.fn()}));vi.mock('@/lib/research/client',()=>({researchRequest:m.request,jsonBody:JSON.stringify}));vi.mock('@/lib/auth/require-user',()=>({requireAuthenticatedUser:async()=>({id:'test'})}));vi.mock('@/lib/actions/finnhub.actions',()=>({getStockQuote:m.quote,getStockValuationBasics:m.light}));vi.mock('@/lib/actions/market-workspace.actions',()=>({getResearchCompanyBasics:m.basics}));
import { getExtendedQuote, getExtendedQuotes, getWatchlistEntryData, getWatchlistMonitor } from '@/lib/actions/watchlist.actions';
import { WATCHLIST_MONITOR_TIMEOUT_MS } from '@/lib/watchlist/read-budget';
const us={ticker:'MSFT',name:'Microsoft',exchange:'NASDAQ',currency:'USD'};
beforeEach(()=>{vi.clearAllMocks();m.basics.mockResolvedValue(us);m.quote.mockResolvedValue({c:100,d:0,dp:0,pc:100,kind:'close',currency:'USD',t:1794733200});m.light.mockResolvedValue({metrics:{metric:{}},profile:{name:'Provider Microsoft'}});m.request.mockResolvedValue({market_cap:123,per:7,currency:'USD',sources:['Capitalización derivada','PER: cierre / EPS (SEC)']});});
describe('watchlist quote and fundamental fallbacks retain source truth',()=>{
    it('uses backend cap/PER when the verified US line has no usable provider metrics',async()=>{const value=await getWatchlistEntryData(' msft ');expect(value).toMatchObject({name:'Microsoft',marketCap:123,marketCapDerived:true,peRatio:7,peKind:'fy',price:100,change:0,changePercent:0,priceKind:'close'});expect(value.peSource).toContain('(SEC)');expect(value.priceAsOf).toBeTruthy();expect(m.request).toHaveBeenCalledWith('/api/watchlist/metrics/MSFT',{timeoutMs:10_000,retryOnTimeout:false});});
    it('prefers canonical backend PER and market cap over Finnhub (A15-4/A18)',async()=>{m.light.mockResolvedValue({metrics:{metric:{marketCapitalization:5,peTTM:12}}});m.request.mockResolvedValue({market_cap:123,per:9.5,currency:'USD',sources:['PER: cierre 2026-12-11 / eps_diluted TTM (cierre 2026-09-30, OFICIAL)']});const value=await getWatchlistEntryData('MSFT');expect(value).toMatchObject({marketCap:123,marketCapDerived:false,peRatio:9.5,peKind:'ttm'});expect(value.peSource).toContain('eps_diluted TTM');expect(m.request).toHaveBeenCalledWith('/api/watchlist/metrics/MSFT',{timeoutMs:10_000,retryOnTimeout:false});});
    it('recomputes PER with the live row price over the canonical EPS (A18)',async()=>{m.quote.mockResolvedValue({c:120,d:20,dp:20,pc:100,kind:'live',currency:'USD',t:1794733200});m.request.mockResolvedValue({market_cap:123,per:10,per_eps:10,per_price:100,per_price_date:'2026-12-11',per_kind:'ttm',currency:'USD',sources:['PER: cierre 2026-12-11 / eps_diluted TTM (cierre 2026-09-30, OFICIAL)']});const value=await getWatchlistEntryData('MSFT');expect(value).toMatchObject({peRatio:12,peKind:'ttm',pePriceKind:'live',pePriceDate:null});expect(value.peSource).toContain('precio vivo');});
    it('without a live price the PER keeps its dated close, visible (A18)',async()=>{m.request.mockResolvedValue({market_cap:123,per:10,per_eps:10,per_price:100,per_price_date:'2026-12-11',per_kind:'ttm',currency:'USD',sources:['PER: cierre 2026-12-11 / eps_diluted TTM (cierre 2026-09-30, OFICIAL)']});const value=await getWatchlistEntryData('MSFT');expect(value).toMatchObject({peRatio:10,pePriceKind:'close',pePriceDate:'2026-12-11'});});
    it('never falls back to Finnhub peTTM when the backend decides PER N/D (A17)',async()=>{m.light.mockResolvedValue({metrics:{metric:{marketCapitalization:5,peTTM:12}}});m.request.mockResolvedValue({market_cap:null,per:null,currency:'USD',sources:['PER: N/D: eps_diluted TTM = -1: sin beneficio no hay PER']});const value=await getWatchlistEntryData('MSFT');expect(value).toMatchObject({peRatio:null,peKind:null,marketCap:null,metricsReadFailed:false});expect(value.peSource).toContain('sin beneficio');});
    it('keeps a failed fundamental read distinct from data unavailable at the source',async()=>{m.request.mockRejectedValue(new Error('offline'));m.quote.mockResolvedValue(null);expect(await getWatchlistEntryData('MSFT')).toMatchObject({metricsReadFailed:true,marketCap:null,peRatio:null,peKind:null,price:null,change:null,changePercent:null});});
    it('does not borrow an unverified listing quote but preserves company-specific backend metrics',async()=>{const basics={...us,exchange:'UNVERIFIED',currency:null,name:''};m.basics.mockResolvedValue(basics);m.request.mockResolvedValue({market_cap:NaN,per:Infinity,currency:'EUR',sources:[]});const value=await getWatchlistEntryData('UNKNOWN');expect(value).toMatchObject({price:null,marketCap:null,peRatio:null,currency:'EUR',metricsNotApplicable:true,metricsReadFailed:false});expect(m.quote).not.toHaveBeenCalled();});
    it('treats missing backend metrics as absent, not a failed read or invented zeros',async()=>{m.basics.mockResolvedValue({...us,exchange:'UNVERIFIED'});m.request.mockResolvedValue(null);expect(await getWatchlistEntryData('UNKNOWN')).toMatchObject({marketCap:null,peRatio:null,peSource:null,metricsReadFailed:false});});
    it('rejects unusable quote/change values and uses the master name rather than provider identity',async()=>{m.quote.mockResolvedValue({c:0,d:Infinity,dp:NaN,pc:0,kind:'close'});expect(await getWatchlistEntryData('MSFT')).toMatchObject({name:'Microsoft',price:null,priceKind:null,priceAsOf:null,change:null,changePercent:null});});
    it('uses a provider name only after a verified master listing exists, and falls back to the symbol if both names are absent',async()=>{m.basics.mockResolvedValue({...us,name:''});expect((await getWatchlistEntryData('MSFT')).name).toBe('Provider Microsoft');expect(m.light).toHaveBeenCalled();m.light.mockResolvedValue(null);expect((await getWatchlistEntryData('MSFT')).name).toBe('MSFT');});
    it('does not fan out to Finnhub profile/metrics when the master already names the company (cap/PER are backend-canonical)',async()=>{const value=await getWatchlistEntryData('MSFT');expect(value).toMatchObject({name:'Microsoft',marketCap:123,peRatio:7});expect(m.light).not.toHaveBeenCalled();});
    it('starts backend metrics before the master resolves instead of chaining behind it',async()=>{let release!: (value: unknown)=>void;const basicsPromise=new Promise((resolve)=>{release=resolve});const pending=getWatchlistEntryData('MSFT',basicsPromise as never);await Promise.resolve();expect(m.request).toHaveBeenCalledWith('/api/watchlist/metrics/MSFT',{timeoutMs:10_000,retryOnTimeout:false});expect(m.quote).not.toHaveBeenCalled();release(us);expect(await pending).toMatchObject({name:'Microsoft',marketCap:123,price:100});});
});
describe('watchlist monitor and extended readers degrade independently',()=>{
    it('skips empty tickers and dates the last good monitor reading instead of silently dropping it', async () => {
        expect(await getWatchlistMonitor([' ', ''])).toEqual({
            items: {}, earningsStatus: 'skipped', unavailable: false, stale: false, staleAsOf: null, missing: [],
        });
        expect(m.request).not.toHaveBeenCalled();
        const items = { MSFT: { symbol: 'MSFT' } };
        m.request.mockResolvedValue({ items, earnings_status: 'ok' });
        expect(await getWatchlistMonitor([' msft ', 'a/b'])).toEqual({
            items, earningsStatus: 'ok', unavailable: true, stale: false, staleAsOf: null, missing: ['A/B'],
        });
        expect(m.request).toHaveBeenLastCalledWith('/api/watchlist/monitor?tickers=MSFT%2CA%2FB', {
            timeoutMs: WATCHLIST_MONITOR_TIMEOUT_MS, retryOnTimeout: false,
        });

        m.request.mockResolvedValue(null);
        const fallback = await getWatchlistMonitor(['MSFT']);
        expect(fallback).toEqual({
            items, earningsStatus: 'unavailable', unavailable: true,
            stale: true, staleAsOf: expect.stringMatching(/^\d{4}-\d{2}-\d{2}T/), missing: [],
        });
        m.request.mockRejectedValue(new Error('offline'));
        expect(await getWatchlistMonitor(['MSFT'])).toEqual(fallback);
    });
    it('normalizes and deduplicates extended quotes but retains failed entries as null',async()=>{m.request.mockImplementation(async(path:string)=>{if(path.includes('FAIL'))throw new Error('offline');return {symbol:'MSFT',price:1};});expect(await getExtendedQuotes([' msft ','MSFT','FAIL',''])).toEqual({MSFT:{symbol:'MSFT',price:1},FAIL:null});expect(m.request).toHaveBeenCalledTimes(2);expect(await getExtendedQuote(' fail ')).toBeNull();expect(await getExtendedQuotes([])).toEqual({});});
});
