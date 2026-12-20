// Real components and app CSS, synthetic authenticated data. Run with CHROME_PATH if using system Chromium.
import { build } from 'vite';
import tailwindcss from '@tailwindcss/postcss';
import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdir } from 'node:fs/promises';
import path from 'node:path';

const output = process.env.JOURNEY_ARTIFACTS ?? '/tmp/discover-alert-journey';
await mkdir(output, { recursive: true });
const root = process.cwd();
const i18n = `import { createFormatters } from '@/lib/format';
import discover from '@/lib/i18n/messages/es/discover.json'; import alerts from '@/lib/i18n/messages/es/alerts.json';
import nav from '@/lib/i18n/messages/es/nav.json'; import calendar from '@/lib/i18n/messages/es/calendar.json';
import screener from '@/lib/i18n/messages/es/screener.json'; import common from '@/lib/i18n/messages/es/common.json';
import researchShared from '@/lib/i18n/messages/es/researchShared.json';
import research from '@/lib/i18n/messages/es/research.json'; import home from '@/lib/i18n/messages/es/home.json';
const dict = { discover, alerts, nav, calendar, screener, common, researchShared, research, home };
const t = (key, vars) => (key.split('.').reduce((obj, part) => obj?.[part], dict) ?? key).replace(/\\{(\\w+)\\}/g, (_, k) => vars?.[k] ?? '');
export const getT = () => t, useT = () => t, getFormat = () => createFormatters('es'), useFormat = getFormat, useLocale = () => 'es';`;
const fakeActions = `export const ok = async () => ({ok:true});
export const addToWatchlist = async () => { sessionStorage.setItem('followed','1'); return { success: true }; };
export const removeFromWatchlist = async () => { sessionStorage.removeItem('followed'); return { success: true }; };
export const createAlertResult = async rule => { sessionStorage.setItem('rule',JSON.stringify(rule)); return {ok:true}; };
export const actOnTriggeredAlert=ok, deleteAlert=ok, getAlertAnalysis=ok, getAlertTickerQuote=ok, setAlertSnooze=ok, updateAlert=ok, reviewResearchExpectations=ok;
export const archiveAlertBacklog=ok, bulkSnoozeAutomaticRules=ok, bulkUnsnoozeAutomaticRules=ok, getAlertBacklogSummary=ok;
const datum = value => ({status:'ok',value,reasonCodes:[]});
export const getUnifiedProPicks = async () => ({ok:true,result:{schemaVersion:'propicks-unified-v1',status:'ok',asOf:'2026-12-10',coverage:{},blocks:{quality:{status:'ok'},valuation:{status:'ok'},dca:{status:'ok'},tracking:{status:'ok'}},items:[{
    instrumentId:'LOCAL',asOf:'2026-12-10',listing:{ticker:'LOCAL',name:'Empresa sintética',status:'listed',instrumentStatus:'active',tradingStatus:'trading'},quality:{passed:true,score:datum(88),reasonCodes:[]},
    valuation:{status:'ok',price:datum(100),fcfYield:datum(0.05),priceToBook:datum(2),marginOfSafety:datum(0.25)},dca:{status:'ok',level:datum(2),confirmedLevel:datum(2)},tracking:{held:false,watched:false},eligibility:{state:'investigate',reasonCodes:[]},reviewReasons:[],evidenceFlags:[],
}]}});`;
const fakeOverview = `export const fetchAlertsOverview = async () => {
    const rule = JSON.parse(sessionStorage.getItem('rule') ?? 'null');
    const source = (new URLSearchParams(location.search)).get('source');
    const ticker = rule?.symbol ?? 'LOCAL';
    const event = {id:1,title:'Aviso sintético',message:'Texto original del aviso',severity:'low',status:'open',alert_type:'news_material_update',channels:[],deliveries:{},ticker,triggeredAt:null,createdAt:'2026-12-10T12:00:00Z',sourceUrl:source==='absent'?null:source==='relative'?'/wrong-source':location.origin + '/Archives/fixture',companyName:'Empresa sintética',eventDate:null,eventDateSource:null,eventForm:null,eventHeadline:'Comunicado sintético del emisor'};
    const alerts = rule ? [{...rule,_id:'local-rule',isActive:true,createdAt:'2026-12-10T12:00:00Z',updatedAt:'2026-12-10T12:00:00Z',channels:[],triggerCount:0}] : [];
    return { result:{ok:true,alerts},telegramStatus:null,recent:[event] };
};`;
const stubs = {
    '@/lib/actions/finnhub.actions': `export const searchStocksWithStatus = async () => ({ok:true,data:[]});`,
    'next/link': `import { createElement } from 'react'; export default ({href,prefetch,scroll,replace,...props}) => createElement('a',{...props,href});`,
    'next/navigation': `export const useSearchParams=()=>new URLSearchParams(location.search); export const usePathname=()=>location.pathname; export const useRouter=()=>({refresh:()=>location.reload()});`,
    'next/dynamic': `import { lazy, createElement, Suspense } from 'react'; export default (load, opts={}) => {const Lazy=lazy(load); return p=>createElement(Suspense,{fallback:opts.loading?createElement(opts.loading):null},createElement(Lazy,p));};`,
    '@/lib/i18n/client': i18n, '@/lib/i18n/server': i18n,
    '@/lib/actions/watchlist.actions': fakeActions, '@/lib/actions/alerts.actions': fakeActions, '@/lib/actions/propicks-unified.actions': fakeActions,
    '@/lib/actions/research.actions': fakeActions, '@/lib/alerts/alerts-overview-fetch': fakeOverview,
    '@/components/search/TickerSearchInput': `export const TickerSearchInput = () => null;`,
};
const bundle = await build({ configFile:false, root, logLevel:'error', resolve:{alias:{'@':root}},
    esbuild:{jsx:'automatic'}, css:{postcss:{plugins:[tailwindcss()]}}, plugins:[{
        name:'local-data-boundaries', enforce:'pre', resolveId(id){ const key = Object.keys(stubs).find(k => id === k || id === root + '/' + k.slice(2) || id === root + '/' + k.slice(2) + '.ts' || id === root + '/' + k.slice(2) + '.tsx'); if (key) return '\0journey:' + key; if(id.startsWith('.') && id.includes('TickerSearchInput')) return '\0journey:@/components/search/TickerSearchInput'; },
        load(id){ if(id.startsWith('\0journey:')) return stubs[id.slice(9)]; },
    }], build:{write:false,minify:false,rollupOptions:{input:path.join(root,'tests/browser/fixtures/discover-alert-journey.tsx')}},
});
const files = new Map(bundle.output.map(item=>['/'+item.fileName,item]));
const entry = bundle.output.find(item=>item.type==='chunk'&&item.isEntry).fileName;
const css = bundle.output.find(item=>item.type==='asset'&&item.fileName.endsWith('.css')).fileName;
const server = createServer((req,res)=>{
    if (req.url === '/Archives/fixture') { res.setHeader('Content-Type', 'text/html; charset=utf-8'); res.end('<h1>Documento primario sintético</h1>'); return; }
    const item = files.get(req.url);
    if (item) { res.setHeader('Content-Type', item.type==='chunk'?'text/javascript':'text/css'); res.end(item.code ?? item.source); return; }
    res.setHeader('Content-Type','text/html');
    res.end(`<!doctype html><html lang="es" class="dark"><head><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/${css}"></head><body><div id="root"></div><script type="module" src="/${entry}"></script></body></html>`);
}).listen(0,'127.0.0.1');
await new Promise(resolve=>server.once('listening',resolve));
const host = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH,args:['--no-sandbox']}: {})});
try {
    const baseline = process.env.JOURNEY_BASELINE === '1';
    for (const width of [320,390,1440]) {
        const page = await browser.newPage({viewport:{width,height:860}});
        await page.context().route('**/*', route => new URL(route.request().url()).origin === host ? route.continue() : route.abort());
        page.setDefaultTimeout(5000);
        const errors=[]; page.on('pageerror',e=>{errors.push(e.message);console.error(e.stack);});
        await page.goto(host+'/discover');
        const idea = page.getByRole('link',{name:'LOCAL',exact:true});
        await idea.waitFor({timeout:4000});
        const propicksCue = await page.locator('a[href="/propicks"]').count();
        await page.screenshot({path:path.join(output,`${width}-discover.png`)});
        await idea.click();
        await page.getByRole('button',{name:'Seguir',exact:true}).click();
        await page.waitForFunction(()=>sessionStorage.getItem('followed')==='1');
        await page.getByRole('link',{name:'Watchlist',exact:true}).click();
        await page.getByRole('button',{name:'Alerta de precio'}).click();
        const target = page.getByRole('textbox',{name:/^Precio objetivo/});
        await target.fill('12,5');
        const popover = page.locator('[data-slot=popover-content]');
        // Wait out Radix entry animation before collecting the layout bounds.
        await popover.evaluate(panel => Promise.all(panel.getAnimations().map(anim => anim.finished)));
        const { x, width: popoverWidth } = await popover.boundingBox();
        const rightGap = width - x - popoverWidth;
        const overflows = await popover.evaluate(panel => panel.scrollWidth > panel.clientWidth);
        if (!baseline) {
            assert.equal(await target.getAttribute('placeholder'), 'Precio objetivo');
            assert.equal(await popover.getByText(/Se guarda solo el número, sin divisa/).count(), 1);
            assert.equal(overflows, false);
            assert.ok(x >= 11.9 && rightGap >= 11.9, `right/left clearance at ${width}: ${rightGap}/${x}`);
        }
        await page.getByRole('button',{name:'+ Alerta'}).click();
        await page.waitForFunction(()=>sessionStorage.getItem('rule'));
        assert.deepEqual(await page.evaluate(()=>JSON.parse(sessionStorage.getItem('rule'))),{symbol:'LOCAL',type:'price_above',condition:{operator:'>',value:12.5}});
        const confirmationRegion = page.locator('[role=status]:visible').filter({hasText:'Alerta creada: LOCAL'});
        if (!baseline) await confirmationRegion.waitFor();
        const confirmation = await confirmationRegion.count();
        const confirmationText = confirmation ? await confirmationRegion.innerText() : null;
        if (!baseline) assert.equal(confirmationText, 'Alerta creada: LOCAL precio por encima de 12,5');
        await page.screenshot({path:path.join(output,`${width}-created.png`)});
        await page.getByRole('link',{name:'Ver alertas',exact:true}).click();
        await page.getByText(/LOCAL.*12,5/).first().waitFor();
        const source = page.getByRole('link',{name:/Abrir (fuente del evento|documento)/});
        await source.waitFor({timeout:4000});
        const sourceLabel = await source.innerText();
        const sourceHeight = (await source.boundingBox()).height;
        const popup = page.waitForEvent('popup',{timeout:5000});
        await source.click();
        const doc = await popup;
        await doc.getByRole('heading',{name:'Documento primario sintético'}).waitFor({timeout:5000});
        assert.equal(doc.url(), host + '/Archives/fixture');
        await doc.close();
        await page.screenshot({path:path.join(output,`${width}-source.png`),fullPage:true});
        await page.goto(host+'/alerts?source=absent');
        await page.getByText('Comunicado sintético del emisor').waitFor();
        const missingCue = await page.getByText('La alerta no incluye un enlace a la fuente.').count();
        // La ausencia no crea un enlace a una fuente inventada ni repite
        // una explicación global en cada tarjeta.
        assert.equal(missingCue, 0);
        assert.equal(await source.count(),0);
        if (!baseline) {
            assert.deepEqual([propicksCue,confirmation,missingCue,sourceHeight>=44],[1,1,0,true]);
            await page.goto(host+'/alerts?source=relative');
            await page.getByText('Comunicado sintético del emisor').waitFor();
            assert.equal(await source.count(),0);
        }
        // Segundo recorrido, sin seguir la empresa al comenzar: la alerta
        // enlaza a su documento y después a SU registro aunque no esté en
        // la primera página del feed de cambios de la ficha.
        await page.evaluate(() => sessionStorage.removeItem('followed'));
        await page.goto(host + '/alerts');
        const eventSource = page.getByRole('link', { name: /^Abrir (fuente del evento|documento)/ });
        const sourcePopup = page.waitForEvent('popup');
        await eventSource.click();
        const opened = await sourcePopup;
        await opened.getByRole('heading', { name: 'Documento primario sintético' }).waitFor();
        await opened.close();
        const research = page.getByRole('link', { name: 'Revisar tesis de LOCAL' });
        await research.click();
        assert.equal(page.url(), host + '/research/LOCAL?view=fuentes#thesis-alert-1');
        const anchoredEvent = page.locator('#thesis-alert-1');
        await anchoredEvent.waitFor();
        await page.waitForFunction(() => document.activeElement?.id === 'thesis-alert-1');
        assert.equal(await anchoredEvent.getByText('Comunicado sintético del emisor').filter({ visible: true }).count(), 1);
        assert.equal(await anchoredEvent.getByRole('link', { name: /^Abrir la fuente/ }).getAttribute('href'), host + '/Archives/fixture');
        await anchoredEvent.locator('a[href="/research/LOCAL?view=thesis"]').click();
        await page.getByRole('region', { name: 'Tesis sintética' }).getByText('La evidencia sintética respalda la lectura de la tesis.').waitFor();
        await page.getByRole('button', { name: 'Seguir', exact: true }).click();
        await page.waitForFunction(() => sessionStorage.getItem('followed') === '1');
        await page.getByRole('link', { name: 'Watchlist', exact: true }).click();
        await page.getByRole('link', { name: 'LOCAL', exact: true }).waitFor();
        await page.reload();
        await page.getByRole('link', { name: 'LOCAL', exact: true }).waitFor();
        const crumbs={};
        for(const route of ['/calendar','/macro-calendar']) {
            await page.goto(host+route);
            crumbs[route]={crumbs:await page.getByTestId('crumbs').innerText(),heading:await page.getByRole('heading').innerText()};
        }
        assert.deepEqual(errors, []);
        console.log(JSON.stringify({width,popover:[x,x+popoverWidth],rightGap,overflows,propicksCue,confirmation,confirmationText,sourceLabel,sourceHeight,missingCue,crumbs}));
        await page.close();
    }
} finally { await browser.close(); server.close(); }
