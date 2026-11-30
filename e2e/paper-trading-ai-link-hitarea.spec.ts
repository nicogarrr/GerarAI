import { readFileSync } from 'node:fs';
import { expect, test, type Browser, type Page } from '@playwright/test';
test.skip(process.env.E2E_UI_RUN !== '1', 'Local UI fixture required');

// Regresión (Auditoría 30-nov-2026, Chrome 375px, prod): el enlace «Ver
// resultados simulados de la IA» de /paper-trading era un inline dentro de
// una frase y PARTÍA en dos líneas (fragmentos 22,86x16 y 205,08x16 px).
// El halo before:-inset-4 solo envolvía el primer fragmento: por
// elementFromPoint la segunda línea respondía en 16 px de alto.
//
// Solución: el enlace sale a su propia línea como caja inline-flex min-h-11
// ATÓMICA (una caja flex no se fragmenta entre líneas) y SIN
// pseudo-elemento. El cambio visual es mínimo: la frase introductoria ya
// terminaba en punto.
//
// Este spec no se fía de las clases: extrae la clase real del fuente,
// monta la frase real con el CSS real de la app y hit-testea en navegador
// a 320 y 375 px. Incluye un control con la clase antigua que DEBE
// fragmentarse: si no discrimina, no vale.

const source = readFileSync('app/(root)/paper-trading/page.tsx', 'utf8');
const linkClass = source.match(/className="(inline-flex min-h-11[^"]*text-teal-300[^"]*)"/)?.[1];
const oldClass = 'text-teal-300 hover:underline';
const INTRO = 'Esta es tu cuenta de práctica manual, separada de las propuestas de la IA. ';
const LABEL = 'Ver resultados simulados de la IA';

async function realAppCss(page: Page): Promise<string> {
    await page.goto('/paper-trading', { waitUntil: 'domcontentloaded' });
    const sheets = await page.locator('link[rel=stylesheet]').evaluateAll(nodes => nodes.map(node => (node as HTMLLinkElement).href));
    expect(sheets.length).toBeGreaterThan(0);
    const css: string[] = [];
    for (const href of sheets) {
        const response = await page.request.get(href);
        expect(response.ok(), href).toBeTruthy();
        css.push(await response.text());
    }
    return css.join('\n');
}

async function isolatedFixture(browser: Browser, css: string, width: number) {
    const context = await browser.newContext({ viewport: { width, height: 812 }, javaScriptEnabled: false });
    const page = await context.newPage();
    await page.setContent(`<style>${css}</style><main class="mx-auto w-full max-w-3xl px-4 py-6">
        <div data-testid="nuevo">
            <p class="mt-3 text-sm text-gray-400">${INTRO}</p>
            <p class="mt-1 text-sm text-gray-400"><a data-testid="n-link" class="${linkClass ?? ''}" href="/propicks?tab=paper">${LABEL}</a>.</p>
        </div>
        <div data-testid="viejo" class="mt-6">
            <p class="mt-3 text-sm text-gray-400" style="width:140px">${INTRO}<a data-testid="v-link" class="${oldClass}" href="/propicks?tab=paper">${LABEL}</a>.</p>
        </div>
    </main>`);
    return { context, page };
}

type Geom = { fragments: number; fragHeights: number[]; height: number; width: number; centerHit: boolean; topLeftHit: boolean };

async function measure(page: Page, testid: string): Promise<Geom> {
    return page.evaluate((id) => {
        const a = document.querySelector<HTMLAnchorElement>(`a[data-testid="${id}"]`);
        if (!a) return { fragments: 0, fragHeights: [], height: 0, width: 0, centerHit: false, topLeftHit: false };
        a.scrollIntoView({ block: 'center' });
        const rects = a.getClientRects();
        const r = a.getBoundingClientRect();
        const at = (x: number, y: number) => document.elementFromPoint(x, y)?.closest('a') === a;
        return {
            fragments: rects.length,
            fragHeights: Array.from(rects).map(fr => Math.round(fr.height * 100) / 100),
            height: Math.round(r.height * 100) / 100,
            width: Math.round(r.width * 100) / 100,
            centerHit: at(r.left + r.width / 2, r.top + r.height / 2),
            topLeftHit: at(r.left + 2, r.top + 2),
        };
    }, testid);
}

for (const width of [320, 375]) {
    test(`enlace IA de /paper-trading: caja atómica >=44 px sin fragmentar a ${width}px`, async ({ page, browser }) => {
        expect(linkClass, 'clase del enlace extraída de paper-trading/page.tsx').toBeTruthy();
        expect(linkClass, 'la solución no puede depender de un pseudo-elemento').not.toContain('before:');
        const css = await realAppCss(page);
        const { context, page: fixture } = await isolatedFixture(browser, css, width);
        try {
            const nuevo = await measure(fixture, 'n-link');
            // Una sola caja (sin fragmentación inline) de al menos 44 px de alto…
            expect(nuevo.fragments, 'el enlace no debe partirse en fragmentos inline').toBe(1);
            expect(nuevo.height).toBeGreaterThanOrEqual(44);
            // …que responde al puntero en el centro y en la esquina superior.
            expect(nuevo.centerHit).toBe(true);
            expect(nuevo.topLeftHit).toBe(true);

            // Control determinista: contenedor de 140 px, más estrecho que
            // cualquier palabra del enlace, así que el inline viejo se parte
            // SIEMPRE; si no lo hace, el fixture no discrimina. La señal del
            // fallo es por fragmento (cada línea responde en ~16 px), no la
            // caja unión.
            const viejo = await measure(fixture, 'v-link');
            expect(viejo.fragments, 'el control con la clase antigua debe fragmentarse').toBeGreaterThan(1);
            expect(Math.max(...viejo.fragHeights), 'cada fragmento del control queda por debajo de 44 px').toBeLessThan(44);
        } finally {
            await context.close();
        }
    });
}
