/**
 * Guard de paridad API / MCP / CLI / OpenAPI.
 *
 * Incidente que lo motiva (2026-12-16): el OpenAPI interno checked-in
 * (`data-engine/openapi.json`) se quedó atrás respecto a las rutas reales
 * —faltaba `GET /api/knowledge-rag/completeness`— y nadie lo vio porque el
 * escáner de contrato solo comprueba las llamadas del frontend, no que
 * toda ruta del backend esté en el esquema. La cifra de herramientas MCP
 * (37) se anuncia en README, docs, landing y ajustes sin que nada la
 * ate al registro real.
 *
 * Este guard ata, sin red y sin ejecutar el backend:
 *  1. Rutas FastAPI (decoradores + prefijos de montaje) == operaciones de
 *     `data-engine/openapi.json`, salvo las excluidas a propósito con
 *     `include_in_schema=False` (API pública v1, gestión de claves, MCP y
 *     honeypot). Si una ruta nueva no se regenera, esto se pone rojo con
 *     la lista exacta: regenera con `npm run generate:openapi`.
 *  2. `lib/research/openapi.generated.ts` anuncia los mismos paths que el
 *     JSON (si se regenera uno y no el otro, rojo).
 *  3. Herramientas MCP del registro == cifra anunciada en README (es/en),
 *     docs/MCP_SOLO_LECTURA.md (título y suma de niveles), portada inglesa,
 *     ajustes/developers (es/en), llms-full.txt y agent-tools.md; y la doc lista cada
 *     herramienta por nombre.
 *  4. API pública v1: rutas == documento OpenAPI público == lista de
 *     /developers == tabla de docs/api-publica.md.
 *  5. llms.txt y agent-tools enlazan /developers y el OpenAPI importable.
 *
 * Ejecución: node --experimental-strip-types --test scripts/api-mcp-openapi-paridad-guard.test.ts
 * (run-guards.mjs lo descubre por glob, como el resto de guards.)
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';

const read = (p: string) => readFileSync(p, 'utf8');
const ROUTES_DIR = 'data-engine/app/api/routes';

// --- 1. Rutas backend -> operaciones esperadas en el OpenAPI interno -------

type Mount = { module: string; variable: string; prefix: string };

function mountsFromRouter(): Mount[] {
    const src = read('data-engine/app/api/router.py');
    const mounts: Mount[] = [];
    // api_router se monta bajo /api en main.py.
    for (const m of src.matchAll(/api_router\.include_router\(\s*([a-z0-9_]+)\.([a-z0-9_]+)([^)]*)\)/gs)) {
        const prefix = /prefix="([^"]*)"/.exec(m[3])?.[1] ?? '';
        mounts.push({ module: m[1], variable: m[2], prefix: `/api${prefix}` });
    }
    return mounts;
}

function mountsFromMain(): Mount[] {
    const src = read('data-engine/main.py');
    const aliases = new Map<string, { module: string; variable: string }>();
    for (const m of src.matchAll(
        /from app\.api\.routes\.([a-z0-9_]+) import ([a-z0-9_]+)(?: as ([a-z0-9_]+))?/g,
    )) {
        aliases.set(m[3] ?? m[2], { module: m[1], variable: m[2] });
    }
    const mounts: Mount[] = [];
    for (const m of src.matchAll(/app\.include_router\(\s*([a-z0-9_]+)([^)]*)\)/gs)) {
        const target = aliases.get(m[1]);
        if (!target) continue; // research_api_router: va por mountsFromRouter
        const prefix = /prefix="([^"]*)"/.exec(m[2])?.[1] ?? '';
        mounts.push({ ...target, prefix });
    }
    return mounts;
}

function nestedMounts(mounts: Mount[]): Mount[] {
    // Un router puede montar otro (settings monta dca_settings en /dca):
    // el prefijo final es el del padre + el del include anidado.
    const extra: Mount[] = [];
    for (const file of readdirSync(ROUTES_DIR).filter((f) => f.endsWith('.py'))) {
        const src = read(`${ROUTES_DIR}/${file}`);
        const aliases = new Map<string, { module: string; variable: string }>();
        for (const m of src.matchAll(
            /from app\.api\.routes\.([a-z0-9_]+) import ([a-z0-9_]+)(?: as ([a-z0-9_]+))?/g,
        )) {
            aliases.set(m[3] ?? m[2], { module: m[1], variable: m[2] });
        }
        for (const m of src.matchAll(/^([a-z0-9_]+)\.include_router\(\s*([a-z0-9_]+)([^)]*)\)/gms)) {
            const target = aliases.get(m[2]);
            if (!target) continue;
            const parentModule = file.replace(/\.py$/, '');
            const parent = mounts.find((x) => x.module === parentModule && x.variable === m[1]);
            assert.ok(parent, `${file}: montaje anidado sin padre conocido (${m[1]})`);
            const prefix = /prefix="([^"]*)"/.exec(m[3])?.[1] ?? '';
            extra.push({ ...target, prefix: parent.prefix + prefix });
        }
    }
    return extra;
}

function expectedOperations(): { expected: Set<string>; excluded: Set<string> } {
    const mounts = [...mountsFromRouter(), ...mountsFromMain()];
    mounts.push(...nestedMounts(mounts));
    const expected = new Set<string>();
    const excluded = new Set<string>();

    for (const file of readdirSync(ROUTES_DIR).filter((f) => f.endsWith('.py') && f !== '__init__.py')) {
        const moduleName = file.replace(/\.py$/, '');
        const src = read(`${ROUTES_DIR}/${file}`);
        const varInSchema = new Map<string, boolean>();
        const varPrefix = new Map<string, string>();
        for (const m of src.matchAll(/^([a-z0-9_]+) = APIRouter\(([^)]*)\)/gm)) {
            varInSchema.set(m[1], !m[2].includes('include_in_schema=False'));
            varPrefix.set(m[1], /prefix="([^"]*)"/.exec(m[2])?.[1] ?? '');
        }
        const record = (variable: string, method: string, path: string, rest: string) => {
            let inSchema = varInSchema.get(variable) ?? true;
            if (rest.includes('include_in_schema=False')) inSchema = false;
            if (rest.includes('include_in_schema=True')) inSchema = true;
            const targets = mounts.filter((x) => x.module === moduleName && x.variable === variable);
            assert.ok(
                targets.length > 0,
                `${file}: @${variable}.${method}("${path}") sin montaje conocido; ` +
                'si es una ruta nueva, móntala en router.py/main.py y regenera el OpenAPI',
            );
            for (const target of targets) {
                const full = target.prefix + (varPrefix.get(variable) ?? '') + path;
                (inSchema ? expected : excluded).add(`${method.toUpperCase()} ${full}`);
            }
        };
        for (const m of src.matchAll(
            /^@([a-z0-9_]+)\.(get|post|put|patch|delete|head|options)\(\s*"([^"]*)"([^)]*)\)/gms,
        )) {
            record(m[1], m[2], m[3], m[4]);
        }
        for (const m of src.matchAll(/^@([a-z0-9_]+)\.api_route\(\s*"([^"]*)"([^)]*)\)/gms)) {
            const methods = /methods=\[([^\]]*)\]/.exec(m[3])?.[1] ?? '"GET"';
            for (const method of methods.matchAll(/"([A-Z]+)"/g)) {
                record(m[1], method[1].toLowerCase(), m[2], m[3]);
            }
        }
    }

    // Rutas de aplicación en main.py (/, /api/csrf-token, ...).
    const main = read('data-engine/main.py');
    for (const m of main.matchAll(/^@app\.(get|post|put|patch|delete)\(\s*"([^"]*)"([^)]*)\)/gms)) {
        const target = m[3].includes('include_in_schema=False') ? excluded : expected;
        target.add(`${m[1].toUpperCase()} ${m[2]}`);
    }
    return { expected, excluded };
}

function specOperations(): Set<string> {
    const spec = JSON.parse(read('data-engine/openapi.json'));
    const ops = new Set<string>();
    for (const [path, operations] of Object.entries(spec.paths)) {
        for (const method of Object.keys(operations as object)) {
            ops.add(`${method.toUpperCase()} ${path}`);
        }
    }
    return ops;
}

describe('paridad OpenAPI interno', () => {
    it('toda ruta del backend está en openapi.json (y nada sobra)', () => {
        const { expected, excluded } = expectedOperations();
        const spec = specOperations();
        // El escáner tiene que seguir viendo el código: si deja de
        // encontrar rutas, el guard pasaría en falso.
        assert.ok(expected.size > 500, `solo ${expected.size} operaciones esperadas`);
        const missing = [...expected].filter((op) => !spec.has(op)).sort();
        const extra = [...spec].filter((op) => !expected.has(op)).sort();
        assert.deepEqual(
            missing, [],
            'rutas sin regenerar en data-engine/openapi.json (npm run generate:openapi)',
        );
        assert.deepEqual(
            extra, [],
            'operaciones en openapi.json sin ruta en el código (¿borrada sin regenerar?)',
        );
        // Las excluidas a propósito no deben colarse en el esquema interno:
        // la v1 pública tiene su propio documento y el MCP no es REST.
        const leaked = [...excluded].filter((op) => spec.has(op)).sort();
        assert.deepEqual(leaked, [], 'rutas include_in_schema=False dentro del OpenAPI interno');
    });

    it('openapi.generated.ts anuncia los mismos paths que openapi.json', () => {
        const spec = JSON.parse(read('data-engine/openapi.json'));
        const generated = read('lib/research/openapi.generated.ts');
        const generatedPaths = new Set(
            [...generated.matchAll(/^\s+"(\/[^"]*)": \{/gm)].map((m) => m[1]),
        );
        assert.ok(generatedPaths.size > 500, `solo ${generatedPaths.size} paths generados`);
        assert.deepEqual(
            [...generatedPaths].sort(),
            Object.keys(spec.paths).sort(),
            'regenera ambos con npm run generate:openapi',
        );
    });
});

// --- 2. Conteo MCP: registro == superficies --------------------------------

function mcpToolNames(): string[] {
    const src = read('data-engine/app/services/mcp_readonly.py');
    const names = [...src.matchAll(/^\s+add\("([a-z0-9_]+)"/gm)].map((m) => m[1]);
    assert.equal(new Set(names).size, names.length, 'herramientas MCP duplicadas en el registro');
    // TOOL_SCOPES no puede nombrar herramientas que no existen.
    const scopesBlock = /TOOL_SCOPES = \{([^}]*)\}/s.exec(src)?.[1] ?? '';
    for (const m of scopesBlock.matchAll(/"([a-z0-9_]+)":/g)) {
        assert.ok(names.includes(m[1]), `TOOL_SCOPES nombra una herramienta inexistente: ${m[1]}`);
    }
    return names;
}

function announcedCount(surface: string, pattern: RegExp): number {
    const match = pattern.exec(read(surface));
    assert.ok(match, `${surface}: no anuncia la cifra de herramientas MCP (${pattern})`);
    return Number(match[1]);
}

describe('paridad MCP', () => {
    it('la cifra anunciada es la del registro en todas las superficies', () => {
        const count = mcpToolNames().length;
        const surfaces: Array<[string, RegExp]> = [
            ['README.md', /\*\*(\d+) herramientas\*\*/],
            ['README.en.md', /\*\*(\d+) tools\*\*/],
            ['docs/MCP_SOLO_LECTURA.md', /solo lectura \((\d+) herramientas\)/],
            ['public/llms-full.txt', /(?:^|\n)- (\d+) read-only tools/],
            // Copy bilingüe de /developers, enlazada desde la navegación pública.
            ['lib/i18n/messages/es/settings.json', /\((\d+) con todos los bloques/],
            ['lib/i18n/messages/en/settings.json', /\((\d+) with every block/],
            ['public/agent-tools.md', /MCP server \((\d+) read-only tools/],
            // La portada inglesa hardcodea la cifra fuera del i18n: sin
            // esta superficie se quedó en 37 con el registro ya en 39.
            ['app/(public)/en/page.tsx', /MCP server with (\d+) tools/],
        ];
        assert.ok(read('app/(public)/developers/page.tsx').includes("t('settings.developers.mcpText')"),
            '/developers ha dejado de mostrar el contrato MCP localizado');
        for (const [surface, pattern] of surfaces) {
            assert.equal(
                announcedCount(surface, pattern), count,
                `${surface} anuncia otra cifra que el registro MCP (${count})`,
            );
        }
    });

    it('docs/MCP_SOLO_LECTURA.md lista cada herramienta y los grupos suman', () => {
        const names = mcpToolNames();
        const doc = read('docs/MCP_SOLO_LECTURA.md');
        const section = doc.split('## Herramientas')[1]?.split('\n## ')[0] ?? '';
        for (const name of names) {
            assert.ok(section.includes(`\`${name}\``), `la doc MCP no lista ${name}`);
        }
        const levels = [...doc.matchAll(/^\| (?:Maestro|Cuenta|Cartera) \| (\d+) \|/gm)]
            .map((m) => Number(m[1]));
        assert.equal(levels.length, 3, 'tabla de grupos MCP incompleta');
        assert.equal(
            levels.reduce((a, b) => a + b, 0), names.length,
            'los grupos MCP (maestro+cuenta+cartera) no suman el registro',
        );
        // La ruta ya no concede cuenta/cartera por tenant declarado en
        // servidor: la doc no puede seguir pidiendo esas variables.
        for (const stale of ['MCP_SOLO_LECTURA_CUENTA_TENANT_ID',
            'MCP_SOLO_LECTURA_CARTERA_TENANT_ID',
            'MCP_SOLO_LECTURA_CUENTA_ENABLED',
            'MCP_SOLO_LECTURA_CARTERA_ENABLED']) {
            assert.ok(!doc.includes(stale),
                `docs/MCP_SOLO_LECTURA.md sigue anunciando ${stale}`);
        }
    });
});

// --- 3. API pública v1: rutas == OpenAPI público == developers == docs -----

const normalizePath = (path: string) =>
    path.split('?')[0].replace(/\{[^}]+\}/g, '{}');

describe('paridad API pública v1', () => {
    it('rutas, documento OpenAPI, /developers y docs anuncian lo mismo', () => {
        const routes = new Set(
            [...read(`${ROUTES_DIR}/public_api.py`).matchAll(/@public_router\.get\("([^"]*)"\)/g)]
                .map((m) => normalizePath(m[1])),
        );
        assert.ok(routes.size >= 10, `solo ${routes.size} rutas públicas encontradas`);

        const service = read('data-engine/app/services/public_api.py');
        const documentSection = service.split('def openapi_document')[1] ?? '';
        const documented = new Set(
            [...documentSection.matchAll(/"(\/api\/v1\/[^"]*)": \{/g)]
                .map((m) => normalizePath(m[1])),
        );
        assert.deepEqual([...documented].sort(), [...routes].sort(),
            'openapi_document() no cubre exactamente las rutas v1');

        const developers = new Set(
            [...read('app/(public)/developers/page.tsx').matchAll(/\['GET (\/api\/v1\/[^']*)'/g)]
                .map((m) => normalizePath(m[1])),
        );
        assert.deepEqual([...developers].sort(), [...routes].sort(),
            '/developers no lista exactamente las rutas v1');

        const docs = new Set(
            [...read('docs/api-publica.md').matchAll(/`GET (\/api\/v1\/[^`]*)`/g)]
                .map((m) => normalizePath(m[1])),
        );
        assert.deepEqual([...docs].sort(), [...routes].sort(),
            'docs/api-publica.md no lista exactamente las rutas v1');
    });

    it('llms.txt y agent-tools enlazan developers y el OpenAPI importable', () => {
        for (const surface of ['public/llms.txt', 'public/agent-tools.md']) {
            const content = read(surface);
            assert.ok(content.includes('https://gerarai.es/developers'),
                `${surface} no enlaza /developers`);
            assert.ok(content.includes('/api/v1/openapi.json?format=raw'),
                `${surface} no enlaza el OpenAPI importable`);
        }
        const agentTools = JSON.parse(read('public/agent-tools.json'));
        assert.equal(agentTools.links?.developers, 'https://gerarai.es/developers');
        assert.equal(
            agentTools.links?.openapi,
            'https://gerarai.es/api/v1/openapi.json?format=raw',
        );
    });

    it('api-catalog y llms-full anuncian lo mismo que el contrato', () => {
        // Catálogo RFC 9727 registrado como ruta pública conocida (si no,
        // el middleware lo cerraría tras sesión o lo daría por 404) y
        // enlazado desde llms.txt, agent-tools y docs.
        const catalog = read('lib/security/api-catalog.ts');
        assert.ok(catalog.includes('https://gerarai.es/api/v1/openapi.json?format=raw'));
        assert.ok(catalog.includes('application/vnd.oai.openapi+json;version=3.1'));
        assert.ok(catalog.includes('https://gerarai.es/.well-known/mcp.json'));
        assert.ok(read('app/.well-known/api-catalog/route.ts')
            .includes('application/linkset+json'));
        assert.ok(read('lib/routing/known-routes.ts')
            .includes("'/.well-known/api-catalog'"));
        assert.ok(read('lib/auth/session-gate.ts')
            .includes("'/.well-known/api-catalog'"));
        for (const surface of ['public/llms.txt', 'public/agent-tools.md',
            'docs/api-publica.md']) {
            const content = read(surface);
            assert.ok(content.includes('/.well-known/api-catalog'),
                `${surface} no enlaza el catálogo de APIs`);
            assert.ok(content.includes('/llms-full.txt'),
                `${surface} no enlaza llms-full.txt`);
        }
        const agentTools = JSON.parse(read('public/agent-tools.json'));
        assert.equal(agentTools.links?.api_catalog,
            'https://gerarai.es/.well-known/api-catalog');
        assert.equal(agentTools.links?.llms_full_txt,
            'https://gerarai.es/llms-full.txt');
        // llms-full lista cada endpoint v1: si la API crece y el fichero
        // no, el agente que lo lea integra contra un contrato viejo.
        const full = read('public/llms-full.txt');
        const routes = read(`${ROUTES_DIR}/public_api.py`);
        for (const m of routes.matchAll(/@public_router\.get\("([^"]+)"/g)) {
            assert.ok(full.includes(m[1]),
                `llms-full.txt no lista ${m[1]}`);
        }
        // robots deja rastrear el descubrimiento aunque /api/ esté
        // bloqueado: la regla específica gana sobre el bloqueo general.
        const publicPages = read('lib/public/public-pages.ts');
        for (const allowed of ["'/llms-full.txt'", "'/.well-known/api-catalog'",
            "'/.well-known/mcp.json'", "'/api/v1/openapi.json'"]) {
            assert.ok(publicPages.includes(allowed),
                `robots no permite ${allowed}`);
        }
        // /me anuncia el OpenAPI importable, no el envoltorio.
        assert.ok(routes.includes('"/api/v1/openapi.json?format=raw"'));
    });

    it('/developers anuncia los códigos y cabeceras reales del contrato', () => {
        // La página prometía X-RateLimit en «cada respuesta» (la raíz 404,
        // el 405 y el 502 del relay no pasan por el contador) y listaba
        // cinco códigos de los diez estables; la comunidad faltaba entre
        // los bloques que una clave puede leer.
        const codes = ['unauthorized', 'forbidden_scope', 'not_found',
            'method_not_allowed', 'invalid_path', 'validation_error',
            'rate_limited', 'internal_error', 'engine_unavailable',
            'rate_limit_unavailable'];
        for (const surface of ['lib/i18n/messages/es/settings.json',
            'lib/i18n/messages/en/settings.json', 'docs/api-publica.md']) {
            const content = read(surface);
            for (const code of codes) {
                assert.ok(content.includes(code),
                    `${surface} no anuncia el código ${code}`);
            }
        }
        assert.ok(!read('lib/i18n/messages/es/settings.json')
            .includes('Cada respuesta lleva X-RateLimit'));
        assert.ok(!read('lib/i18n/messages/en/settings.json')
            .includes('Every response carries X-RateLimit'));
    });
});

// --- 4. Paginación: toda lista v1 pagina igual en todas las superficies ----

describe('paridad de paginación API/MCP/CLI', () => {
    it('limit+offset en ruta, OpenAPI, developers, docs, MCP y CLI', () => {
        const routes = read(`${ROUTES_DIR}/public_api.py`);
        const service = read('data-engine/app/services/public_api.py');
        const developers = read('app/(public)/developers/page.tsx');
        const docs = read('docs/api-publica.md');
        const cli = read('cli/src/commands.mjs');
        // Listas v1 paginables: ninguna se trunca en silencio a su limit.
        const lists: Array<[string, string]> = [
            ['/api/v1/companies', 'search'],
            ['/api/v1/propicks', 'propicks'],
            ['/api/v1/watchlist', 'watchlist'],
            ['/api/v1/community/theses', 'community'],
        ];
        for (const [path, cliCommand] of lists) {
            assert.ok(developers.includes(`${path}?`) &&
                developers.split(path)[1].split("'")[0].includes('offset='),
                `/developers no anuncia offset en ${path}`);
            assert.ok(docs.split(`GET ${path}?`)[1]?.split('`')[0].includes('offset='),
                `docs/api-publica.md no anuncia offset en ${path}`);
            assert.ok(cli.includes(`async ${cliCommand}(`), `CLI sin comando ${cliCommand}`);
        }
        // Ruta y contrato: cada handler de lista declara offset y el
        // documento OpenAPI lo publica como parámetro.
        assert.ok((routes.match(/offset: int = Query\(default=0, ge=0\)/g) ?? []).length >= 5,
            'faltan offset en rutas v1 de lista');
        assert.ok((service.match(/"name": "offset"/g) ?? []).length >= 5,
            'faltan offset en openapi_document()');
        // MCP: las herramientas de lista paginables anuncian offset.
        const mcp = read('data-engine/app/services/mcp_readonly.py');
        for (const tool of ['consultar_watchlist', 'consultar_propicks', 'consultar_comunidad']) {
            const block = mcp.split(`add("${tool}"`)[1]?.split('add("')[0] ?? '';
            assert.ok(block.includes('"offset"'), `MCP ${tool} no anuncia offset`);
        }
        // CLI: community y propicks piden la página al servidor y avisan.
        for (const command of ['community', 'propicks']) {
            const block = cli.split(`async ${command}(`)[1]?.split('async ')[0] ?? '';
            assert.ok(block.includes('offsetFlag(flags)'), `CLI ${command} sin --offset`);
            assert.ok(block.includes('has_more'), `CLI ${command} no avisa has_more`);
        }
    });
});

// --- 6. Contrato desarrollador: OpenAPI tipado + discovery MCP -------------

describe('contrato desarrollador verificable', () => {
    it('cada operación v1 declara esquema 200 tipado y ejemplo', () => {
        const service = read('data-engine/app/services/public_api.py');
        const schemas = read('data-engine/app/schemas/public_v1.py');
        const wired = [...service.matchAll(/success_schema="([A-Za-z]+)"/g)]
            .map((m) => m[1]);
        assert.ok(wired.length >= 13, `solo ${wired.length} operaciones tipadas`);
        for (const name of wired) {
            assert.ok(schemas.includes(`class ${name}(`),
                `${name} cableado en el OpenAPI pero no definido en public_v1.py`);
        }
        // Bearer y X-API-Key como alternativas, CORS/sandbox declarados.
        for (const marker of ['"bearerAuth"', '"apiKeyHeader"', '"x-cors"',
            '"x-mcp"', '"x-sandbox"', '_error_response(']) {
            assert.ok(service.includes(marker), `openapi_document sin ${marker}`);
        }
    });

    it('discovery MCP público, registrado y enlazado', () => {
        const discovery = read('lib/security/mcp-discovery.ts');
        assert.ok(discovery.includes('https://gerarai.es/api/mcp'));
        assert.ok(discovery.includes('sandbox: null'),
            'el discovery debe declarar que no hay sandbox anónimo');
        assert.ok(read('app/.well-known/mcp.json/route.ts')
            .includes('buildMcpDiscovery'));
        assert.ok(read('lib/routing/known-routes.ts')
            .includes("'/.well-known/mcp.json'"));
        assert.ok(read('lib/auth/session-gate.ts')
            .includes("'/.well-known/mcp.json'"));
        const agentTools = JSON.parse(read('public/agent-tools.json'));
        assert.equal(agentTools.links?.mcp_discovery,
            'https://gerarai.es/.well-known/mcp.json');
        // Errores del transporte MCP en JSON-RPC, no {detail} de FastAPI.
        const mcpRoute = read('data-engine/app/api/routes/mcp_readonly.py');
        assert.ok(mcpRoute.includes('class McpTransportError'));
        assert.ok(!mcpRoute.includes('HTTPException'),
            'el transporte MCP volvió a responder {detail}');
    });
});

// --- 7. Funcionalidades actuales anunciadas (Fuentes / OpenRouter) ----------

describe('paridad de funcionalidades anunciadas', () => {
    it('README y portada inglesa describen Fuentes personales y OpenRouter, disponibles en Ajustes', () => {
        // Fuentes personales (Ajustes -> Conexiones, nueve fuentes) y
        // «Conectar OpenRouter» entraron en main sin que README ni
        // landing los contaran: la superficie pública se quedó atrás
        // respecto al producto (auditoría 2026-12-16).
        const readmeEs = read('README.md');
        const readmeEn = read('README.en.md');
        for (const marker of ['Fuentes personales', 'docs/fuentes-personales.md', 'OpenRouter']) {
            assert.ok(readmeEs.includes(marker), `README.md no cuenta ${marker}`);
        }
        for (const marker of ['Personal data sources', 'docs/fuentes-personales.md', 'OpenRouter']) {
            assert.ok(readmeEn.includes(marker), `README.en.md no cuenta ${marker}`);
        }
        // Honestidad del anuncio: no vender como activas las fuentes que
        // hoy solo se guardan (docs/fuentes-personales.md).
        assert.ok(readmeEs.includes('solo se guardan'),
            'README.md debe declarar las fuentes que solo se guardan');
        assert.ok(readmeEn.includes('store-only'),
            'README.en.md debe declarar las fuentes store-only');
        // La portada ES es deliberadamente compacta. El detalle se
        // anuncia en el README ES y se consume desde Ajustes en ambas lenguas.
        assert.match(readmeEs, /Conectar OpenRouter[^\n]*con un clic/);
        assert.match(readmeEn, /one-click "Connect OpenRouter"/);
        const landingEn = read('app/(public)/en/page.tsx');
        assert.match(landingEn, /Optionally connect OpenRouter in one click or store your own data-source keys/);
        assert.ok(read('components/settings/LlmSettingsForm.tsx').includes("t('settings.llm.connectOpenrouter')"),
            'Ajustes → IA debe mostrar el botón de OpenRouter');
        assert.ok(read('app/(root)/settings/conexiones/page.tsx').includes("t('settings.dataProviders.title')"),
            'Ajustes → Conexiones debe mostrar Fuentes personales');
        for (const [locale, connect] of [['es', 'Conectar OpenRouter'], ['en', 'Connect OpenRouter']]) {
            const messages = JSON.parse(read(`lib/i18n/messages/${locale}/settings.json`));
            assert.equal(messages.llm.connectOpenrouter, connect);
        }
        // La doc enlazada existe y nombra las nueve fuentes.
        const doc = read('docs/fuentes-personales.md');
        for (const source of ['FRED', 'EIA', 'Companies House', 'OpenFIGI', 'FMP',
            'Finnhub', 'Tiingo', 'Twelve Data', 'Alpha Vantage']) {
            assert.ok(doc.includes(source), `docs/fuentes-personales.md sin ${source}`);
            assert.ok(readmeEs.includes(source), `README.md sin la fuente ${source}`);
        }
    });
});
