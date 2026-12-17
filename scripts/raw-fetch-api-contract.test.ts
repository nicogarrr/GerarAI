/**
 * fetch() crudo a '/api/...' nunca apunta a una ruta inexistente.
 *
 * El contrato front-back lo vigila contract-drift.mjs, pero ese checker solo
 * ve las llamadas que pasan por los helpers (researchRequest/getJson/...).
 * Los fetch() crudos se le escapaban por los DOS extremos:
 *
 *  1. Navegador -> Next: `fetch('/api/companies/X/extended-quote')` en un
 *     componente pega contra el route handler de app/api/ (capa BFF), no
 *     contra FastAPI. Si ese route.ts no existe, el catch-all [...rest]
 *     devuelve un 404 JSON y la UI degrada en silencio.
 *  2. Route handler -> FastAPI: `fetch(`${BACKEND_URL}/api/thesis/X/epub`)`
 *     en un route.ts llama al data-engine SIN pasar por researchRequest:
 *     contract-drift no lo ve y una ruta renombrada en el backend romperia
 *     el handler en produccion sin que ningun check lo gritara.
 *
 * El matcher compara SEGMENTO A SEGMENTO y ANCLADO (misma cantidad de
 * segmentos salvo [...rest]), nunca por texto ni por prefijo:
 *   - Segmento de llamada estatico casa con segmento de ruta estatico
 *     identico o con uno dinamico ([param] Next / {param} OpenAPI):
 *     '/api/companies/KRKNF/extended-quote' casa con [ticker]/extended-quote.
 *   - Segmento de llamada con interpolacion (${...}) es un hueco que casa
 *     con CUALQUIER segmento de ruta, pero sigue contando como UN segmento:
 *     '/api/companies/${t}' NO casa con '/api/companies/[ticker]/extended-quote'
 *     (le sobra un segmento) ni con '/api/companies' (le falta uno).
 *   - Una interpolacion cuyo cuerpo contiene '?' es una QUERY CONDICIONAL
 *     (p.ej. `${recoverListing ? '?resolveListing=1' : ''}`): el path acaba
 *     justo antes y el match queda anclado — no es una cola libre.
 *   - '[...rest]' Next casa uno o mas segmentos finales.
 *
 * Las llamadas cuya URL no es un literal (fetch(url) con variable) no se
 * pueden auditar estaticamente. Las que existen (2026-10-31) estan auditadas
 * a mano y fijadas en DYNAMIC_KNOWN: todas o son a proveedores externos o
 * construyen el path desde literales que ya se verifico que existen. Una
 * llamada dinamica NUEVA (fichero nuevo o contador que crece) rompe el
 * guard; una que desaparece tambien (fail-closed: encoge la lista en el
 * mismo PR, como la baseline de find-dead-code).
 *
 * Ejecucion: node --experimental-strip-types --test scripts/raw-fetch-api-contract.test.ts
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs';
import { join, relative } from 'node:path';
import { signInSocial } from 'better-auth/api';
import ts from 'typescript';

const ROOT = process.cwd();

function walk(dir: string, out: string[] = []): string[] {
    for (const entry of readdirSync(dir)) {
        if (entry === 'node_modules' || entry.startsWith('.') || entry === 'e2e' || entry === 'qa-e2e') continue;
        const full = join(dir, entry);
        if (statSync(full).isDirectory()) walk(full, out);
        else if (/\.(ts|tsx)$/.test(entry) && !/\.(test|spec|d)\.tsx?$/.test(entry)) out.push(full);
    }
    return out;
}

// --- Lado llamada: literal -> segmentos de path -----------------------------

type CallSeg = { kind: 'static'; text: string } | { kind: 'dynamic' };

/**
 * Convierte el literal crudo en segmentos de path anclados.
 * Devuelve tambien si el destino es el backend (URL absoluta o host
 * interpolado: `${BACKEND_URL}/api/...`) o Next (relativa '/api/...').
 */
function toCallSegs(raw: string): { segs: CallSeg[]; backend: boolean } | null {
    const backend = /^https?:\/\//.test(raw) || raw.startsWith('${');
    // Una interpolacion con '?' en el cuerpo es query condicional: el path
    // termina donde empieza ese ${...} (anclado, no cola libre).
    const holeRe = /\$\{([^}]*)\}/g;
    let end = raw.length;
    for (const m of raw.matchAll(holeRe)) {
        if (m[1].includes('?')) { end = m.index!; break; }
    }
    // Query estatica fuera de interpolaciones.
    const q = raw.slice(0, end).indexOf('?');
    if (q !== -1) end = q;
    let path = raw.slice(0, end);
    const i = path.indexOf('/api/');
    if (i === -1) return null;
    path = path.slice(i).replace(/\/+$/, '');
    const segs: CallSeg[] = path.split('/').filter((s) => s.length > 0).map((s) =>
        s.includes('${') ? { kind: 'dynamic' } : { kind: 'static', text: s },
    );
    return { segs, backend };
}

// --- Lado ruta: arbol Next y OpenAPI -> segmentos patron --------------------

type RouteSeg = { kind: 'static'; text: string } | { kind: 'param' } | { kind: 'rest' };

function parseRouteSegs(routePath: string): RouteSeg[] {
    return routePath.split('/').filter((s) => s.length > 0).map((s) => {
        if (/^\[\.\.\.[^\]]+\]$/.test(s)) return { kind: 'rest' };
        if (/^\[[^\]]+\]$/.test(s)) return { kind: 'param' };
        if (/^\{[^}]+\}$/.test(s)) return { kind: 'param' };
        return { kind: 'static', text: s };
    });
}

function nextRoutes(): { route: string; segs: RouteSeg[] }[] {
    const base = join(ROOT, 'app', 'api');
    const out: { route: string; segs: RouteSeg[] }[] = [];
    const walkRoutes = (dir: string): void => {
        for (const entry of readdirSync(dir)) {
            const full = join(dir, entry);
            if (statSync(full).isDirectory()) { walkRoutes(full); continue; }
            if (entry === 'route.ts' || entry === 'route.tsx') {
                const p = '/api/' + relative(base, dir).split('\\').join('/');
                const segs = parseRouteSegs(p);
                // El catch-all [...rest] es la red 404: casar SOLO con el ES
                // llamar a una ruta inexistente (esa es su funcion), asi que
                // nunca es destino valido de una llamada.
                if (segs.some((seg) => seg.kind === 'rest')) continue;
                out.push({ route: p, segs });
            }
        }
    };
    if (existsSync(base)) walkRoutes(base);
    return out;
}

function backendRoutes(): { route: string; segs: RouteSeg[] }[] {
    const spec = JSON.parse(readFileSync(join(ROOT, 'data-engine', 'openapi.json'), 'utf8'));
    const main = readFileSync(join(ROOT, 'data-engine/main.py'), 'utf8');
    const hidden: string[] = [];
    if (/^app\.include_router\(public_api_router\)/m.test(main)) {
        const source = readFileSync(join(ROOT, 'data-engine/app/api/routes/public_api.py'), 'utf8');
        hidden.push(...Array.from(source.matchAll(/^@public_router\.get\("(\/api\/v1\/[^"\n]+)"\)/gm), ([, path]) => path));
    }
    return [...Object.keys(spec.paths ?? {}), ...hidden].map((p) => ({ route: p, segs: parseRouteSegs(p) }));
}

/** Match anclado segmento a segmento; 'rest' exige al menos un segmento. */
function routeMatches(call: CallSeg[], route: RouteSeg[]): boolean {
    let i = 0;
    let j = 0;
    while (j < route.length) {
        const r = route[j];
        if (r.kind === 'rest') return i < call.length; // 1+ segmentos
        if (i >= call.length) return false; // a la llamada le faltan segmentos
        const c = call[i];
        if (r.kind !== 'param' && c.kind !== 'dynamic' && r.kind === 'static' && r.text !== c.text) return false;
        i++;
        j++;
    }
    return i === call.length; // anclado: no puede sobrar ni faltar nada
}

function matchRoute(call: CallSeg[], routes: { route: string; segs: RouteSeg[] }[]): string | null {
    for (const r of routes) if (routeMatches(call, r.segs)) return r.route;
    return null;
}

// --- Extraccion de fetch() ---------------------------------------------------

type Call = { file: string; line: number; raw: string; method: string | undefined };

function extractFetchCalls(file: string, src: string): { calls: Call[]; dynamic: number } {
    const source = ts.createSourceFile(file, src, ts.ScriptTarget.Latest, true);
    const calls: Call[] = [];
    let dynamic = 0;
    function visit(node: ts.Node): void {
        if (ts.isCallExpression(node)) {
            const callee = node.expression;
            const isFetch = ts.isIdentifier(callee) && callee.text === 'fetch'
                || ts.isPropertyAccessExpression(callee) && callee.name.text === 'fetch';
            if (isFetch) {
                const [input, options] = node.arguments;
                if (!input || !(ts.isStringLiteralLike(input) || ts.isTemplateExpression(input))) {
                    dynamic++;
                } else {
                    // Conservar las interpolaciones del path, sin escanear
                    // comentarios ni snippets de documentación.
                    const raw = input.getText(source).slice(1, -1);
                    if (raw.includes('/api/')) {
                        const property = options && ts.isObjectLiteralExpression(options)
                            ? options.properties.find((item) => ts.isPropertyAssignment(item)
                                && (ts.isIdentifier(item.name) || ts.isStringLiteralLike(item.name)) && item.name.text === 'method')
                            : undefined;
                        const method = property && ts.isPropertyAssignment(property) && ts.isStringLiteralLike(property.initializer)
                            ? property.initializer.text.toUpperCase() : options ? undefined : 'GET';
                        calls.push({ file, line: source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1, raw, method });
                    }
                }
            }
        }
        ts.forEachChild(node, visit);
    }
    visit(source);
    return { calls, dynamic };
}

function rawFetchCalls(file: string) {
    return extractFetchCalls(relative(ROOT, file), readFileSync(file, 'utf8'));
}

// Contrato externo auditado, no un prefijo que exima otros hosts o rutas.
function isExternalOpenRouterExchange(call: Call): boolean {
    return call.file === 'lib/settings/openrouter-oauth.ts'
        && call.raw === 'https://openrouter.ai/api/v1/auth/keys'
        && call.method === 'POST';
}

function matchesDelegatedContract(call: Call, back: ReturnType<typeof backendRoutes>): boolean | undefined {
    const src = (file: string) => readFileSync(join(ROOT, file), 'utf8');
    if (call.raw === '/api/auth/sign-in/social' && call.method === 'POST') {
        const oauth = signInSocial();
        // Probar la ruta concreta de la dependencia, no aceptar todo /api/auth.
        const route = src('app/api/auth/[...all]/route.ts');
        const auth = src('lib/better-auth/auth.ts');
        return oauth.path === '/sign-in/social' && oauth.options.method === 'POST'
            && /auth\.handler\(request\)/.test(route) && /export \{[^}]*handler as POST/.test(route)
            && !/\bbasePath\s*:\s*(?!['"]\/api\/auth['"])/.test(auth);
    }
    if (call.file === 'app/api/mcp/route.ts' && call.raw === '${BACKEND_URL}/api/mcp' && call.method === 'POST') {
        return /^app\.include_router\(mcp_readonly_router\)/m.test(src('data-engine/main.py'))
            && /^@router\.post\("\/api\/mcp", include_in_schema=False\)/m.test(src('data-engine/app/api/routes/mcp_readonly.py'));
    }
    if (call.file === 'app/api/v1/[...path]/route.ts') {
        // Probar el relay antes del matcher normal: un hueco genérico no puede
        // quedar validado por casualidad al coincidir con v1/me o v1/portfolio.
        if (call.raw !== '${BACKEND_URL}/api/v1/${safePath}${url.search}' || call.method !== 'GET') return false;
        // Solo el relay concreto recibe una lista de segmentos de Next. No
        // tratar un path de v1 desconocido en otros llamantes como válido.
        const relay = src(call.file);
        return /safePath = path\.map\(\(segment\) => encodeURIComponent\(segment\)\)\.join\('\/'\)/.test(relay)
            && /\brelay\(request, path\)/.test(relay)
            && back.some(({ route }) => route === '/api/v1/openapi.json')
            && back.some(({ route }) => route === '/api/v1/companies/{ticker}/valuation');
    }
    return undefined;
}

/**
 * Censo de fetch() con URL no literal, auditado a mano el 2026-10-31:
 *  - ObsidianVaultCard: VAULT_URL es la constante literal '/api/obsidian/vault.zip' (existe app/api/obsidian/vault.zip/route.ts).
 *  - export.actions: EXPORT_PATHS deriva '/api/export/{year}' (en OpenAPI).
 *  - privacy.actions: backendUrl() tipa el path como union de literales '/api/privacy/export' | '/api/privacy/account' (ambos en OpenAPI).
 *  - lib/research/zip-proxy: el helper de las rutas .zip (vault y tesis); path literal o con ticker, ambos en OpenAPI.
 *  - live-quotes, screener, newsSources, finnhub, propicksSignals: URLs de PROVEEDORES externos (Yahoo, Finnhub, FRED, stooq, Alpha Vantage, NewsAPI, Marketaux); ninguna toca '/api/'.
 *  - cboe-options (2026-11-18): delayed quotes API de CBOE (proveedor EXTERNO, endpoint público sin auth);
 *    su path contiene '/api/' por nombre propio de CBOE ('/api/global/delayed_quotes/...'), nunca es ruta interna:
 *    la base vive en la constante CBOE_DELAYED_QUOTES_BASE y el fetch solo interpola el símbolo.
 *  - lib/home/read-section.ts: readHomeSection(url, …) recibe la URL, pero los únicos valores posibles
 *    son las cuatro rutas de HomeUrl ('/api/home/portfolio', '/api/home/alerts', '/api/home/thesis',
 *    `/api/home/watchlist?limit=${WATCHLIST_PREVIEW_LIMIT}`), que casan con app/api/home/{portfolio,alerts,thesis,watchlist}/route.ts.
 *  - sec-universe-search (2026-11-19): SEC_TICKERS_URL es la constante literal
 *    'https://www.sec.gov/files/company_tickers_exchange.json' (registro OFICIAL
 *    de emisores de la SEC, dominio externo fijo); ninguna toca '/api/'.
 *  - report-client-error (2026-12-07): fetch(CLIENT_ERRORS_ENDPOINT, ...) usa la constante literal
 *    '/api/client-errors' (existe app/api/client-errors/route.ts, POST); es el respaldo de sendBeacon.
 *  - app/api/moat/ranking (2026-12-10): proxy same-origin al data-engine; fetch(upstream) con
 *    upstream = BACKEND_URL + path literal '/api/moat/ranking' (solo se interpolan searchParams);
 *    es backend EXTERNO firmado con researchIdentityHeaders, nunca una ruta Next interna.
 *  - DeferredAnalystPanels (2026-12-10): readSection(url) recibe la URL, pero los unicos valores
 *    posibles son los 2 literales de sus llamadas (`/api/companies/${symbol}/analyst-targets` y
 *    `.../analyst-history`), que casan con app/api/companies/[ticker]/{analyst-targets,analyst-history}/route.ts.
 */
const DYNAMIC_KNOWN: Record<string, number> = {
    // #9711: lectura server-only de recursos públicos por token; los callers
    // (public-shared-list, public-thesis) construyen 2 URLs FastAPI bajo
    // BACKEND_URL con el token validado por TOKEN_PATTERN antes de llamar.
    'lib/research/public-share-fetch.ts': 1,
    'lib/research/zip-proxy.ts': 1,
    'components/export/ObsidianVaultCard.tsx': 1,
    'lib/actions/export.actions.ts': 1,
    // Fetch dinámico a dos URLs del Tesoro compuestas desde FISCAL, y a
    // la referencia BCE desde una URL fija de Frankfurter: ambos externos.
    'lib/actions/free-sources.actions.ts': 1,
    'lib/free-sources/ecb-eurusd.ts': 1,
    'lib/actions/live-quotes.actions.ts': 1,
    'lib/actions/newsSources.actions.ts': 3,
    'lib/actions/privacy.actions.ts': 2,
    'lib/upstream/finnhub.ts': 1,
    // boundedFetch de /api/logo: fetch a dominio EXTERNO (icono del sitio de la
    // empresa, validado por isSafeIconUrl en site-icon), nunca a /api/.
    'app/api/logo/[ticker]/route.ts': 1,
    'lib/utils/propicksSignals.ts': 1,
    'lib/home/read-section.ts': 1,
    'lib/market/sec-universe-search.ts': 1,
    'lib/report-client-error.ts': 1,
    'app/api/moat/ranking/route.ts': 1,
    'components/research/DeferredAnalystPanels.tsx': 1,
};

test('contrato: todo fetch() crudo a /api/ apunta a una ruta que existe', () => {
    const next = nextRoutes();
    const back = backendRoutes();
    assert.ok(next.length > 5, `arbol app/api sospechosamente pequeno (${next.length}): fallo cerrado`);
    assert.ok(back.length > 100, `OpenAPI sospechosamente pequeno (${back.length}): fallo cerrado`);

    const files = [...walk(join(ROOT, 'components')), ...walk(join(ROOT, 'hooks')), ...walk(join(ROOT, 'lib')), ...walk(join(ROOT, 'app'))];
    assert.ok(files.length > 50, 'barrido de ficheros sospechosamente pequeno: fallo cerrado');

    const misses: string[] = [];
    const dynamics = new Map<string, number>();
    let checked = 0;
    let externalOpenRouterExchanges = 0;
    for (const f of files) {
        const { calls, dynamic } = rawFetchCalls(f);
        if (dynamic) dynamics.set(relative(ROOT, f), dynamic);
        for (const c of calls) {
            if (isExternalOpenRouterExchange(c)) {
                externalOpenRouterExchanges++;
                continue;
            }
            const parsed = toCallSegs(c.raw);
            if (!parsed) continue;
            checked++;
            const hit = matchesDelegatedContract(c, back) ?? matchRoute(parsed.segs, parsed.backend ? back : next);
            if (!hit) misses.push(`${c.file}:${c.line} -> ${parsed.backend ? 'FastAPI' : 'Next'} ${c.raw}`);
        }
    }
    assert.deepEqual(Object.fromEntries(dynamics), DYNAMIC_KNOWN,
        'fetch() con URL en variable fuera del censo auditado (o una conocida dejo de existir: encoge DYNAMIC_KNOWN en el mismo PR)');
    // 2026-11-01: las dos descargas del memo (.md y .pdf) comparten ahora un
    // unico fetch auditado en lib/thesis/fetch-memo.ts; eran 2 llamadas.
    assert.ok(checked >= 9, `solo ${checked} fetch crudos auditados (habia 9+ en 2026-11): fallo cerrado`);
    assert.equal(externalOpenRouterExchanges, 1, 'el intercambio externo auditado debe existir exactamente una vez');
    assert.deepEqual(misses, [], `fetch() a rutas inexistentes:\n${misses.join('\n')}`);
});

test('scanner: un snippet no es una llamada; una URL real sí cuenta', () => {
    const sample = [
        'const docs = `fetch("/api/v1/no-ejecutable")`;',
        '// fetch("/api/comentario");',
        'fetch(`/api/v1/companies/${ticker}/valuation`, { method: "GET" });',
        'globalThis.fetch(url);',
    ].join('\n');
    const { calls, dynamic } = extractFetchCalls('fixture.ts', sample);
    assert.deepEqual(calls, [{ file: 'fixture.ts', line: 3, raw: '/api/v1/companies/${ticker}/valuation', method: 'GET' }]);
    assert.equal(dynamic, 1);
});

test('los contratos delegados son concretos y no abren otros catch-all', () => {
    const back = backendRoutes();
    const relay = { file: 'app/api/v1/[...path]/route.ts', line: 1, raw: '${BACKEND_URL}/api/v1/${safePath}${url.search}', method: 'GET' };
    assert.ok(matchesDelegatedContract(relay, back));
    assert.equal(matchesDelegatedContract({ ...relay, file: 'components/Other.tsx' }, back), undefined);
    assert.equal(matchesDelegatedContract({ ...relay, method: 'POST' }, back), false);
    assert.equal(matchRoute(toCallSegs('https://gerarai.es/api/v1/no-existe')!.segs, back), null);
    assert.equal(matchRoute(toCallSegs('/api/auth/no-existe')!.segs, nextRoutes()), null);
});

test('matcher: ruta inventada falla aunque el prefijo exista', () => {
    const next = nextRoutes();
    // Cola dinamica real: un segmento hueco NO abre la cola.
    assert.equal(matchRoute(toCallSegs('/api/companies/${ticker}/inventado')!.segs, next), null);
    // Un segmento de menos y un segmento de mas: anclado en ambos sentidos.
    assert.equal(matchRoute(toCallSegs('/api/companies/${ticker}')!.segs, next), null,
        'app/api/companies/[ticker] no tiene route.ts propio: un hueco no puede casar con prefijos mas largos');
    assert.equal(matchRoute(toCallSegs('/api/companies/${ticker}/extended-quote/extra')!.segs, next), null);
    assert.equal(matchRoute(toCallSegs('/api/definitivamente-no-existe')!.segs, next), null);
    assert.equal(matchRoute(toCallSegs('/api/definitivamente-no-existe')!.segs, backendRoutes()), null);
});

test('matcher: cola de parametro vs query condicional', () => {
    const next = nextRoutes();
    // Query condicional dentro de ${...}: el path acaba antes del hueco y el
    // match queda anclado a la ruta exacta (ni mas corta ni mas larga).
    const conQuery = toCallSegs("/api/companies/${encodeURIComponent(t)}/extended-quote${rec ? '?resolveListing=1' : ''}")!;
    assert.deepEqual(conQuery.segs, [
        { kind: 'static', text: 'api' },
        { kind: 'static', text: 'companies' },
        { kind: 'dynamic' },
        { kind: 'static', text: 'extended-quote' },
    ]);
    assert.equal(matchRoute(conQuery.segs, next), '/api/companies/[ticker]/extended-quote');
    // La misma ruta sin la query condicional: identico resultado.
    const sinQuery = toCallSegs('/api/companies/${encodeURIComponent(t)}/extended-quote')!;
    assert.equal(matchRoute(sinQuery.segs, next), '/api/companies/[ticker]/extended-quote');
    // Query estatica fuera de interpolacion tambien se corta.
    assert.equal(matchRoute(toCallSegs('/api/news/${id}/translation?lang=en')!.segs, next), '/api/news/[eventId]/translation');
});

test('matcher: ruta Next dinamica real casa con llamada estatica', () => {
    const next = nextRoutes();
    // [ticker] como PATRON: una llamada estatica casa con el segmento dinamico.
    assert.equal(matchRoute(toCallSegs('/api/companies/KRKNF/extended-quote')!.segs, next), '/api/companies/[ticker]/extended-quote');
    assert.equal(matchRoute(toCallSegs('/api/logo/PNG.V')!.segs, next), '/api/logo/[ticker]');
    // Backend: {param} igual, y fetch con ${BACKEND_URL} va contra el OpenAPI.
    // Con segmentos de llamada dinamicos varias rutas pueden ser compatibles
    // (un hueco casa tambien con un estatico como 'jobs'): el guard prueba
    // "existe alguna ruta compatible" (fail-open en la ambiguedad, fail-closed
    // en los estaticos, que es donde viven los renombrados). Por eso aqui se
    // aserta la compatibilidad con la ruta pretendida, no el orden de busqueda.
    const back = backendRoutes();
    const epub = toCallSegs('${BACKEND_URL}/api/thesis/${encodeURIComponent(t)}/epub')!;
    assert.ok(epub.backend);
    assert.ok(matchRoute(epub.segs, back), 'alguna ruta compatible existe');
    assert.ok(routeMatches(epub.segs, parseRouteSegs('/api/thesis/{ticker}/epub')));
    const feed = toCallSegs('https://engine.internal/api/calendar/feed/${token}.ics')!;
    assert.ok(feed.backend);
    assert.ok(routeMatches(feed.segs, parseRouteSegs('/api/calendar/feed/{filename}')));
    // El catch-all [...rest] NO tapa rutas inexistentes: es la red 404 y
    // casar solo con el es precisamente lo que el guard tiene que pillar.
    assert.equal(matchRoute(toCallSegs('/api/cualquier/cosa/larga')!.segs, next), null);
    assert.equal(matchRoute(toCallSegs('/api/companies/${ticker}/inventado-largo/profundo')!.segs, next), null);
});


test('el OAuth externo no exime rutas internas ni otros orígenes absolutos', () => {
    const file = 'lib/settings/openrouter-oauth.ts';
    const parse = (literal: string, method: string, source = file) =>
        extractFetchCalls(source, `fetch('${literal}', { method: '${method}' });`).calls[0];
    const url = 'https://openrouter.ai/api/v1/auth/keys';
    assert.equal(isExternalOpenRouterExchange(parse(url, 'POST')), true);
    assert.equal(isExternalOpenRouterExchange(parse(url, 'GET')), false);
    assert.equal(isExternalOpenRouterExchange(parse(url, 'POST', 'app/api/other/route.ts')), false);
    assert.equal(isExternalOpenRouterExchange(parse('https://other.example/api/v1/auth/keys', 'POST')), false);
    assert.equal(isExternalOpenRouterExchange(parse('https://openrouter.ai/api/v1/auth/not-keys', 'POST')), false);
    const relative = parse('/api/v1/auth/not-keys', 'POST');
    assert.equal(isExternalOpenRouterExchange(relative), false);
    const parsed = toCallSegs(relative.raw);
    assert.ok(parsed && !parsed.backend);
    assert.equal(matchRoute(parsed.segs, nextRoutes()), null);
});
