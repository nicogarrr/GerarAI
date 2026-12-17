import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadMessages } from './i18n-messages.mjs';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { MODULES, TABS, asView, canonicalViewUrl, legacyResearchRedirect, moduleHref, subrouteRedirect, tabHref, type View } from '../lib/research/research-views.ts';

describe('ficha en una fila de tres pestañas: mapeo de vistas', () => {
    it('las tres pestañas abren su módulo de entrada', () => {
        assert.equal(TABS.length, 3);
        // Los nombres visibles viven en el diccionario (research.tabs.*, los pinta
        // CompanyNavigation via TAB_LABEL_KEYS): aquí se fijan esos valores.
        const tabsEs = (loadMessages('es').dict as Record<string, Record<string, Record<string, string>>>).research.tabs;
        assert.deepEqual(TABS.map((t) => tabsEs[t.key]), ['Resumen', 'Valoración y finanzas', 'Datos y fuentes']);
        assert.equal(asView('resumen'), 'overview');
        assert.equal(asView('tesis'), 'overview');
        assert.equal(asView('finanzas'), 'valuation');
        assert.equal(asView('valoracion'), 'valuation');
        assert.equal(asView('seguimiento'), 'documents');
        assert.equal(asView('fuentes'), 'documents');
    });
    it('cada módulo cuelga de la pestaña acordada', () => {
        const tabOf = (key: string) => MODULES.find((m) => m.key === key)?.tab;
        // Auditoría 5: tesis y debate a Resumen; Finanzas a Valoración y
        // finanzas; Seguimiento a Datos y fuentes.
        for (const key of ['overview']) assert.equal(tabOf(key), 'resumen');
        for (const key of ['thesis', 'market-opportunity', 'peers', 'moat']) assert.equal(tabOf(key), 'resumen');
        for (const key of ['financials', 'terminal', 'capital']) assert.equal(tabOf(key), 'valoracion');
        for (const key of ['valuation', 'model', 'supuestos']) assert.equal(tabOf(key), 'valoracion');
        for (const key of ['changes', 'holders', 'insiders', 'politicos', 'directiva', 'lecciones']) assert.equal(tabOf(key), 'fuentes');
        for (const key of ['documents', 'sources', 'chat', 'noticias']) assert.equal(tabOf(key), 'fuentes');
        assert.equal(MODULES.length, 21);
    });
    it('las claves de módulo y los grupos históricos siguen abriendo lo suyo', () => {
        assert.equal(asView('moat'), 'overview');
        assert.equal(asView('capital'), 'valuation');
        assert.equal(asView('numeros'), 'valuation');
        assert.equal(asView('mas'), 'documents');
        assert.equal(asView('entender'), 'overview');
        assert.equal(asView('valorar'), 'valuation');
        assert.equal(asView('seguir'), 'documents');
    });
    it('claves desconocidas o ausentes caen en la vista general', () => {
        assert.equal(asView(undefined), 'overview');
        assert.equal(asView(''), 'overview');
        assert.equal(asView('no-existe'), 'overview');
    });
    it('el lookup legacy no hereda del prototipo de Object', () => {
        for (const trap of ['constructor', 'toString', '__proto__', 'hasOwnProperty', 'valueOf']) {
            const v: View = asView(trap);
            assert.equal(typeof v, 'string', `${trap} no debe devolver una función heredada`);
            assert.equal(v, 'overview', `${trap} debe caer en la vista general`);
        }
        const src = readFileSync('lib/research/research-views.ts', 'utf8');
        assert.match(src, /new Map<string, View>/, 'el mapa legacy es un Map, no un Record');
    });
    it('una URL por contenido: módulos y grupos redirigen a su URL canónica', () => {
        assert.equal(canonicalViewUrl('AAPL', undefined), null);
        assert.equal(canonicalViewUrl('AAPL', 'finanzas'), '/research/AAPL?view=valoracion#financieros');
        assert.equal(canonicalViewUrl('AAPL', 'moat'), '/research/AAPL#foso');
        assert.equal(canonicalViewUrl('AAPL', 'overview'), '/research/AAPL');
        assert.equal(canonicalViewUrl('AAPL', 'numeros'), '/research/AAPL?view=valoracion#financieros');
        assert.equal(canonicalViewUrl('AAPL', 'no-existe'), null);
        assert.equal(tabHref('AAPL', 'resumen'), '/research/AAPL');
        for (const m of MODULES) {
            const href = moduleHref('AAPL', m);
            const base = 'anchor' in m ? `${tabHref('AAPL', m.tab)}#${m.anchor}` : tabHref('AAPL', m.tab);
            assert.equal(href, base, `${m.key} tiene su URL canónica`);
        }
        for (const [sub, expected] of [
            ['financial-terminal', '/research/AAPL?view=valoracion#terminal'],
            ['share-capital', '/research/AAPL?view=valoracion#dilucion'],
            ['driver-assumptions', '/research/AAPL?view=valoracion#supuestos'],
            ['management-credibility', '/research/AAPL?view=fuentes#directiva'],
            ['decision-lessons', '/research/AAPL?view=fuentes#lecciones'],
        ] as const) {
            assert.equal(subrouteRedirect('AAPL', sub), expected, `${sub} redirige a su sección`);
        }
    });

    it('las URLs históricas redirigen en el middleware (307 real, antes de renderizar)', () => {
        // Un redirect() en page.tsx salta con la carcasa de loading.tsx ya
        // enviada y React lo degrada a redirección de cliente («Switched to
        // client rendering»: sin JS la ficha se queda en «Cargando…» para
        // siempre; run CI 11603, e2e/research-controls-hydration.spec.ts).
        const mw = readFileSync('middleware.ts', 'utf8');
        assert.match(mw, /legacyResearchRedirect\(request\.nextUrl\.pathname, request\.nextUrl\.search\)/);
        assert.match(mw, /NextResponse\.redirect\(new URL\(researchTarget, request\.url\), 307\)/);
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        assert.ok(!page.includes('canonicalViewUrl('), 'la página ya no redirige ?view=: lo hace el middleware');
    });
    it('legacyResearchRedirect: mapeo, conservación de parámetros y exclusiones', () => {
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=thesis'), '/research/MSFT?section=tesis-actual');
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=tesis'), '/research/MSFT?section=tesis-actual');
        assert.equal(legacyResearchRedirect('/research/MSFT', ''), null);
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=moat&chat=abc'), '/research/MSFT?chat=abc#foso');
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=numeros'), '/research/MSFT?view=valoracion&section=financieros');
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=overview'), '/research/MSFT');
        assert.equal(legacyResearchRedirect('/research/MSFT', '?view=no-existe'), null);
        assert.equal(legacyResearchRedirect('/research/MSFT/financial-terminal', '?metrics=revenue&years=5&foo=1'), '/research/MSFT?view=valoracion&metrics=revenue&years=5#terminal');
        assert.equal(legacyResearchRedirect('/research/MSFT/share-capital', ''), '/research/MSFT?view=valoracion#dilucion');
        // La tesis imprimible pública y el resto de subrutas NO se tocan.
        assert.equal(legacyResearchRedirect('/research/MSFT/tesis', ''), null);
        assert.equal(legacyResearchRedirect('/research/MSFT/filings', ''), null);
        assert.equal(legacyResearchRedirect('/research', '?view=thesis'), null);
        assert.equal(legacyResearchRedirect('/portfolio', '?view=thesis'), null);
    });
    it('la página compone cada pestaña como secciones seguidas con título y ancla', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        // Las tres pestañas con sus secciones.
        for (const anchor of ['tesis-actual', 'financieros', 'terminal', 'dilucion', 'valoracion', 'modelo', 'supuestos', 'oportunidad', 'comparables', 'foso', 'cambios', 'superinversores', 'directiva', 'lecciones', 'documentos', 'fuentes', 'chat']) {
            const inline = page.includes(`id: '${anchor}'`);
            const optional = page.includes(`optionalSection('${anchor}'`);
            assert.ok(inline || optional, `sección ${anchor} presente`);
        }
        // Sumario local de la pestaña: nunca otra barra global.
        const esResearch = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
        assert.ok(page.includes("aria-label={t('research.fichaOnThisPage')}"), 'sumario local via i18n');
        assert.equal(esResearch['fichaOnThisPage'], 'En esta página', 'el literal ES visible no cambia');
        // Las secciones no principales degradan a aviso inline, nunca a vacío.
        assert.ok(page.includes("optionalSection('terminal', t('research.fichaSecTerminal')"), 'terminal con título i18n');
        assert.equal(esResearch['fichaSecTerminal'], 'Terminal financiero', 'el literal ES visible no cambia');
        // Reintento por router.refresh (ResearchRetryButton): un retryHref
        // ancla a la misma URL no re-ejecuta la lectura de la sección.
        assert.match(page, /<SectionLoadError locale=\{locale\} title=\{title\} \/>/);
        assert.ok(!/<SectionLoadError[^>]*retryHref/.test(page), 'sin retryHref-ancla en SectionLoadError');
    });

    it('el resumen conserva el acceso al modelo completo en su ancla canónica', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        // Forma vigente: el corte publishable vive en el helper (coverage-state.ts).
        assert.match(page, /\?view=valoracion#modelo`\}[^>]*>\{valuationIsPublishable\(snapshot\.model_summary\.status, snapshot\.model_summary\.publishable\) \? t\('research\.fichaModelPublishable'\) : t\('research\.fichaModelBlocked'\)\}/, 'el estado sigue enlazando al modelo');
        const modelStart = page.indexOf('const buildModelSection');
        const modelEnd = page.indexOf('const buildMarketOpportunitySection', modelStart);
        assert.ok(modelStart > 0 && modelEnd > modelStart, 'sección Modelo identificada');
        const modelView = page.slice(modelStart, modelEnd);
        assert.match(modelView, /await viewData\('model'\)/, 'sigue leyendo el modelo real');
        assert.match(modelView, /<LongTermModelPanel model=\{model\?\.status === 'not_generated' \? null : model\} ticker=\{ticker\}/, 'conserva el panel completo y su estado vacío');
        const richPanel = readFileSync('components/research/FundamentalModelPanels.tsx', 'utf8');
        assert.match(richPanel, />\{ti\('research\.model\.title'\)\}<\/h2>/, 'conserva el título en la vista rica');
        assert.equal(JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8')).model.title, 'Modelo fundamental a largo plazo');
        assert.match(richPanel, /model\.horizon_years/, 'conserva el horizonte');
        assert.match(richPanel, /frameworkLabel\(model\.framework\.label\)/, 'conserva el framework');
        // Forma vigente: variable local via modelIsPublishable(model).
        assert.match(richPanel, /modelIsPublishable\(model\)/, 'conserva el estado publicable');
    });

    it('los paneles del resumen van plegados por defecto en móvil (feedback Nico)', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        // «Por dónde seguir» se retiró a propósito del overview (sus seis
        // destinos viven en la ficha integral; comentario en page.tsx).
        const expectedTitles = { fichaFinancialQuality: 'Calidad financiera según la empresa', fichaLatestChanges: 'Últimos cambios' };
        const ES = JSON.parse(readFileSync('lib/i18n/messages/es/research.json', 'utf8'));
        for (const [key, title] of Object.entries(expectedTitles)) {
            assert.equal(ES[key], title, `clave ${key} conserva el título visible`);
            const i = page.indexOf(`title={t('research.${key}')}`);
            assert.ok(i > 0, `panel ${title} existe`);
            const openTag = page.slice(page.lastIndexOf('<Panel', i), i);
            assert.ok(openTag.includes('collapsible="mobile"'), `panel ${title} plegable en móvil`);
            // Plegable != oculto: `hidden md:block` deja el collapsible muerto y
            // en móvil el panel desaparece del todo (caso «Por dónde seguir», cuyos
            // 4 saltos no están en el menú de cabecera móvil).
            assert.ok(!openTag.includes('hidden md:block'), `panel ${title} no se oculta en móvil: va plegado`);
        }
        // «Última tesis» es lo esencial de la ficha: abierta en móvil, con veredicto y cifras clave.
        const tesis = page.indexOf("title={t('research.fichaLatestThesis')}");
        assert.ok(!page.slice(page.lastIndexOf('<Panel', tesis), tesis).includes('collapsible'), 'Última tesis no se pliega');
    });
});
