/**
 * Presupuesto de módulos CLIENTE por ruta, medido desde el grafo de imports
 * (sin `next build`, que no es viable en cajas pequeñas).
 *
 * Un módulo cuenta como cliente cuando él o un ancestro tiene el pragma
 * 'use client' y no es un archivo 'use server' (Next lo sustituye por un stub
 * RPC: ni sus bytes ni sus imports van al bundle del navegador). Los
 * `import type` no emiten código y se ignoran. Los `import()` dinámicos se
 * cuentan: son chunks aparte, pero siguen siendo JS de cliente que el
 * navegador acaba descargando al usar la ruta.
 *
 * Los techos son los módulos contados HOY (2026-12-03, main dc67417, caminante
 * corregido tras auditoría: la frontera 'use client' cuenta) más un
 * margen del 15% (mínimo +3) para absorber crecimiento legítimo pequeño.
 * Si una ruta necesita subir el techo de verdad: sube la constante de esa
 * ruta en CEILINGS con la justificación en la descripción de la PR, como en
 * los demás guards del repo. Bajar el techo cuando una ruta adelgaza es
 * gratis y bienvenido.
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const SRC_EXT = ['.tsx', '.ts', '.jsx', '.js'];
const IMPORT_RE = /^\s*import\s+(?!type\b)(?:[^'"]*from\s+)?['"]([^'"]+)['"]/gm;
const DYN_IMPORT_RE = /import\s*\(\s*['"]([^'"]+)['"]\s*\)/g;
const USE_CLIENT_RE = /^\s*['"]use client['"]/m;
const USE_SERVER_RE = /^\s*['"]use server['"]/m;

function resolve(spec: string, fromFile: string): string | null {
    let base: string;
    if (spec.startsWith('@/')) base = path.join(ROOT, spec.slice(2));
    else if (spec.startsWith('.')) base = path.resolve(path.dirname(fromFile), spec);
    else return null; // paquete externo: el tree-shaking real solo se mide con build
    for (const cand of [...SRC_EXT.map((e) => base + e), ...SRC_EXT.map((e) => path.join(base, `index${e}`)), base]) {
        if (existsSync(cand)) return cand;
    }
    return null;
}

function read(f: string): string {
    try { return readFileSync(f, 'utf-8'); } catch { return ''; }
}

/** Cuenta los módulos cliente alcanzables desde las entradas dadas. */
function countClientModules(entries: string[]): number {
    const client = new Set<string>();
    const seen = new Set<string>();
    const visit = (f: string, inClient: boolean): void => {
        if (seen.has(f)) return;
        seen.add(f);
        const head = read(f).slice(0, 2000);
        if (USE_SERVER_RE.test(head)) return; // stub RPC
        // La frontera cuenta: un módulo 'use client' alcanzado desde uno
        // servidor ES JS de navegador (no solo sus imports).
        const here = inClient || USE_CLIENT_RE.test(head);
        if (here) client.add(f);
        const src = read(f);
        for (const re of [IMPORT_RE, DYN_IMPORT_RE]) {
            re.lastIndex = 0;
            let m: RegExpExecArray | null;
            while ((m = re.exec(src))) {
                const r = resolve(m[1], f);
                if (r) visit(r, here || re === DYN_IMPORT_RE);
            }
        }
    };
    for (const e of entries) {
        const abs = path.join(ROOT, e);
        if (existsSync(abs)) visit(abs, false);
    }
    return client.size;
}

const SHELL = ['app/layout.tsx', 'app/(root)/layout.tsx'];
const shellCount = countClientModules(SHELL);

/** Techo = número pineado +15% (mínimo +3). El número pineado es el de hoy. */
function ceiling(pinned: number): number {
    return pinned + Math.max(3, Math.ceil(pinned * 0.15));
}

// Sobre b263b6f4 el shell gana dos módulos respecto a b56e51af: las
// preferencias de lectura heredadas (#9996, 7033f26e) y la señal de 404
// del banner PWA (#10037, efc0eeda). /screeners cuenta el mismo shell.
// Remedir el pin no aumenta el techo anterior (134 + margen = 155).
// #10140 añade lib/search-query.ts para normalizar consultas; sólo cambia
// la medición del shell y /screeners, no el techo aprobado.
const shellBudget = { pinned: 137, max: 155 };

const CEILINGS: Array<{ name: string; entries: string[]; pinned: number; max?: number }> = [
    // 90 -> 93 (2026-12-07, medido con el propio caminante): +3 módulos cliente legítimos
    // desde el pin: lib/brain/doctrine-route.ts (#6869, GlobalBrainPanel) y
    // components/errors/ClientErrorListeners.tsx + lib/report-client-error.ts (#6906).
    // 93 -> 97 (2026-12-07, medido con el propio caminante): +4 módulos cliente legítimos
    // desde el pin: components/pwa/InstallPromptBanner.tsx (f4045df, PWA fase 1: banner
    // de instalación en app/layout.tsx) + lib/pwa/platform.ts (creado en 9a05df7, lo
    // importa el banner) y lib/ai/ai-availability-fetch.ts (8e525a8, perf ficha: el
    // aviso de disponibilidad del Cerebro global pasa de server action a GET) +
    // lib/search/popular-stocks-fetch.ts (adb2582, perf inicio: SearchCommand pasa de
    // server action a GET).
    // 97 -> 98 (2026-12-07, medido con el propio caminante sobre gate/b17 04e9d37):
    // +1 módulo cliente legítimo: lib/i18n/t.ts, que entra en el grafo del shell cuando
    // 1bd8e8b (fix i18n quema_de_caja a claves es/en) importa esT en
    // lib/research/thesis-code-label.ts (cadena: (root)/layout -> GlobalBrainPanel ->
    // BrainLibraryAnswer -> ThesisMarkdown -> thesis-text -> thesis-code-label -> i18n/t).
    // 99 -> 102 (2026-12-10, medido con el propio caminante, diff de listados del shell entre
    // 1b35dcf9a (99) y main 3fd728996 (102)): +3 módulos cliente, sin bajas:
    // components/brain/HeaderBrainButton.tsx (#7298, Cerebro en la cabecera) y
    // components/ui/lazy-toaster.tsx + lib/lazy-toast.ts (#7349/#7382, sonner diferido
    // tras la hidratación: los bytes del Toaster salen de la primera carga; el grafo
    // estático los sigue contando por el import dinámico).
    // 98 -> 99 (2026-12-08, medido con el propio caminante, diff de listados del shell entre
    // main 480ecd9f (98) y main 041027d7 (99)): +1 módulo cliente, lib/brain/proposed-actions.ts,
    // que entra en el grafo del shell con #7194 (W-G6, acciones propuestas clicables y
    // confianza visible en el panel del Cerebro). Sin otros añadidos ni bajas.
    // 102 -> 104 (2026-12-10, medido con el propio caminante): +2 modulos cliente,
    // los chunks diferidos components/UserDropdownMenu.tsx (#7523, menu del avatar
    // con next/dynamic) y components/search/TickerSearchResultsPopover.tsx (#7542,
    // desplegable del buscador en chunk propio). Sin otros anadidos ni bajas.
    // 104 -> 111 y rutas re-pineadas a lo medido (2026-12-12, main fe5d7f8e,
    // ronda enfocada guards): el bundle llevaba rojo invisible (Actions sin
    // arrancar por facturacion) y el crecimiento de las rondas A12-A15
    // (cache de vistas privadas, campana de alertas en cabecera, banners de
    // datos obsoletos, paneles nuevos de ficha/cartera) no se habia
    // re-pineado. No es un cheque en blanco: cada pin es el conteo medido
    // hoy y el techo sigue siendo pin+15%; adelgazar el shell (lazy) queda
    // como trabajo de rendimiento, no se esconde aqui.
    // 111 -> 116 (A24, 2026-12-12, diff de listados del caminante entre
    // fe5d7f8e y main 267d3090): +5 modulos cliente legitimos del shell, sin
    // bajas: components/brain/BrainAnswerMarkdown.tsx +
    // components/research/MarkdownImage.tsx (markdown del Cerebro) y
    // lib/search/palette-fit.ts + lib/search/priority-symbols-fetch.ts +
    // lib/search/recent-stocks.ts (buscador Ctrl+K de la ronda 13).
    // 116 -> 118 (2026-12-13, medido con el propio caminante sobre main
    // 3755564): +2 modulos cliente legitimos del shell, sin bajas:
    // components/analytics/AnalyticsBeacon.tsx (beacon de la analitica
    // agregada RGPD, montado en app/layout.tsx solo con el flag publico
    // NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED=true; el import es estatico y
    // el caminante lo cuenta aunque el flag este apagado) +
    // lib/analytics/aggregate.ts (del que el beacon solo usa la clave de
    // opt-out; el bundle real lo tree-shakea, el caminante cuenta el
    // modulo entero). /screeners cuenta solo el shell: mismo 118. El resto
    // de pines no se toca: su margen del 15% absorbe la deriva medida.
    // Re-pineado a lo medido (2026-12-15, Ola0 G7/QA-06, caminante propio):
    // shell 118->149, inicio 150->206, ficha 218->273, screener 135->191,
    // portfolio 212->279, watchlist 170->220, temas 117->154,
    // settings 113->152, inversores 118->156. Crecimiento acumulado de las
    // rondas del 13-15 dic (comunidad, niveles, cartera publica, graficos)
    // mientras Actions no arrancaba por facturacion y el guard rojo no se
    // veia; mismo criterio que el re-pineo del 2026-12-12. No es cheque en
    // blanco: cada pin es el conteo medido hoy y el techo sigue pin+15%;
    // adelgazar el shell (lazy/diferir islas) queda como trabajo de
    // rendimiento declarado, no escondido aqui.
    // Shell 149->136 (2026-12-16, medido con el caminante sobre main
    // 0d9698f): -13 modulos cliente tras las limpiezas de fichas/duplicados
    // de la noche del 15-16 dic (p. ej. #9614 retiro duplicados de
    // ayuda/panel). El resto de pines no se toca: su conteo sigue bajo su
    // techo pin+15%.
    // Shell 136->135 (2026-12-16, medido con el caminante sobre main
    // 753d1239): -1 modulo cliente — LocaleBoundaryLink (#9877) concentro el
    // cruce de idiomas y una isla dejo de colgar del shell. Direccion
    // favorable; el techo sigue siendo techo.
    // Rutas re-pineadas a lo medido (2026-12-16, caminante replicado sobre
    // main 1f81df88): inicio 206->195, ficha 273->262, screeners 149->135
    // (solo shell), screener 191->176, portfolio 279->268, watchlist
    // 220->214, temas 154->140, settings 152->138, inversores 156->142.
    // Las rutas adelgazaron con las limpiezas de duplicados y el pin viejo
    // dejaba ~25% de holgura real (pin+15% sobre un pin ya inflado); bajar
    // el pin devuelve el ratchet a pin+15% sobre el conteo de hoy. El shell
    // sigue en 135, exacto.
    // Shell 135->134 (2026-12-16, medido con el caminante sobre main
    // b56e51af: la sanidad del caminante contaba 134 y el pin seguia en
    // 135). Direccion favorable; /screeners cuenta solo el shell y baja
    // con el. El resto de pines no se toca: su conteo sigue bajo su techo.
    { name: 'shell (app + (root) layout)', entries: SHELL, ...shellBudget },
    { name: '/inicio', entries: [...SHELL, 'app/(root)/inicio/page.tsx'], pinned: 195 },
    { name: '/research/[ticker]', entries: [...SHELL, 'app/(root)/research/[ticker]/page.tsx'], pinned: 262 },
    { name: '/screeners', entries: [...SHELL, 'app/(root)/screeners/page.tsx'], ...shellBudget }, // redirect a /screener: cuenta solo el shell
    { name: '/screener', entries: [...SHELL, 'app/(root)/screener/page.tsx'], pinned: 176 },
    { name: '/portfolio', entries: [...SHELL, 'app/(root)/portfolio/page.tsx'], pinned: 268 },
    { name: '/watchlist', entries: [...SHELL, 'app/(root)/watchlist/page.tsx'], pinned: 214 },
    { name: '/temas', entries: [...SHELL, 'app/(root)/temas/page.tsx'], pinned: 140 },
    { name: '/settings', entries: [...SHELL, 'app/(root)/settings/page.tsx'], pinned: 138 },
    { name: '/inversores', entries: [...SHELL, 'app/(root)/inversores/page.tsx'], pinned: 142 },
];

describe('client-module-budget-guard', () => {
    it('el shell compartido coincide con el número pineado (sanidad del caminante)', () => {
        // El pin medido del shell es independiente de su techo aprobado.
        const shellPin = CEILINGS.find((c) => c.name.startsWith('shell'))!.pinned;
        assert.equal(shellCount, shellPin, `el caminante cuenta ${shellCount} módulos en el shell y el pin es ${shellPin}; si el código del caminante no cambió, actualiza el pin en CEILINGS (ver cabecera)`);
    });
    for (const { name, entries, pinned, max } of CEILINGS) {
        const limit = max ?? ceiling(pinned);
        const margin = max === undefined ? ' +15%' : ', techo fijo';
        it(`${name}: <= ${limit} módulos cliente (pineado ${pinned}${margin})`, () => {
            const count = countClientModules(entries);
            assert.ok(count <= limit, `${name} tiene ${count} módulos cliente y el techo es ${limit} (pin ${pinned}). Justifica en la PR cualquier aumento de techo.`);
        });
    }
});
